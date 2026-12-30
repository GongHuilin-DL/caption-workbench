"""ProviderRegistry：CRUD、KeyVault 恢复、导入导出（WP1/WP3）。"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.core.keyvault import KeyVault, KeyVaultError
from app.providers.adapters.openai_compat import make_adapter
from app.providers.capabilities import ProviderSpec

# 导出时永不出现的字段
_SENSITIVE = ("api_key", "key", "secret", "token", "password", "enc_value", "nonce", "tag")


def _row_to_spec(r) -> ProviderSpec:
    return ProviderSpec(
        id=r["id"], name=r["name"], kind=r["kind"], adapter=r["adapter"],
        base_url=r["base_url"], model_id=r["model_id"],
        capabilities=json.loads(r["capabilities_json"] or "{}"),
        proxy_override=json.loads(r["proxy_override_json"]) if r["proxy_override_json"] else None,
        secret_ref=r["secret_ref"], enabled=bool(r["enabled"]),
        preset_id=r["preset_id"], note=r["note"] or "",
    )


class ProviderRegistry:
    def __init__(self, db, vault: KeyVault) -> None:
        self.db = db
        self.vault = vault
        self.degraded: list[str] = []

    # --- 启动自动加载（决策 3） ---
    def load_all(self) -> dict:
        self.degraded = []
        if not self.vault.available:
            self.degraded.append(self.vault.degraded_reason or "KeyVault 未就绪")
        rows = self.db.query("SELECT * FROM providers ORDER BY created_at")
        specs = [_row_to_spec(r) for r in rows]
        resolved = 0
        for s in specs:
            try:
                if KeyVault.read_secret(self.db, s.id, self.vault) is not None:
                    resolved += 1
            except KeyVaultError as e:
                # 不带明文、不抛异常阻断启动
                self.degraded.append(f"{s.id}: {type(e).__name__}")
        return {"loaded": len(specs), "secrets_resolved": resolved,
                "degraded": list(self.degraded)}

    def secret(self, provider_id: str) -> str | None:
        try:
            return KeyVault.read_secret(self.db, provider_id, self.vault)
        except KeyVaultError:
            return None

    # --- CRUD ---
    def list(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM providers ORDER BY created_at")
        out = []
        for r in rows:
            d = dict(r)
            d["capabilities"] = json.loads(d.pop("capabilities_json") or "{}")
            d["proxy_override"] = json.loads(d.pop("proxy_override_json") or "null") \
                if d.get("proxy_override_json") else None
            d["has_secret"] = bool(self.db.query(
                "SELECT 1 FROM provider_secrets WHERE provider_id=?", (r["id"],)))
            d["api_key"] = "****" if d["has_secret"] else ""
            for k in ("enc_value", "nonce", "tag"):
                d.pop(k, None)
            out.append(d)
        return out

    def get(self, provider_id: str) -> ProviderSpec | None:
        rows = self.db.query("SELECT * FROM providers WHERE id=?", (provider_id,))
        return _row_to_spec(rows[0]) if rows else None

    def create(self, body: dict[str, Any]) -> str:
        pid = body.get("id") or uuid.uuid4().hex
        now = time.time()
        self.db.execute(
            "INSERT INTO providers(id,name,kind,adapter,base_url,model_id,capabilities_json,"
            "proxy_override_json,secret_ref,enabled,preset_id,note,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, body["name"], body["kind"], body.get("adapter", "openai_compat"),
             body.get("base_url", ""), body.get("model_id", ""),
             json.dumps(body.get("capabilities") or {}, ensure_ascii=False),
             json.dumps(body["proxy_override"]) if body.get("proxy_override") else None,
             body.get("secret_ref"), 1 if body.get("enabled", True) else 0,
             body.get("preset_id"), body.get("note", ""), now, now),
        )
        key = body.get("api_key")
        if key and key != "****":
            KeyVault.save_secret(self.db, pid, self.vault, key)
        return pid

    def update(self, provider_id: str, patch: dict[str, Any]) -> bool:
        rows = self.db.query("SELECT * FROM providers WHERE id=?", (provider_id,))
        if not rows:
            return False
        allowed = ("name", "kind", "adapter", "base_url", "model_id", "secret_ref",
                   "enabled", "preset_id", "note")
        sets, vals = [], []
        for k in allowed:
            if k not in patch:
                continue
            v = patch[k]
            if k == "enabled":
                v = 1 if v else 0
            sets.append(f"{k}=?")
            vals.append(v)
        for k, col in (("capabilities", "capabilities_json"),
                       ("proxy_override", "proxy_override_json")):
            if k in patch:
                sets.append(f"{col}=?")
                vals.append(json.dumps(patch[k], ensure_ascii=False)
                            if patch[k] is not None else None)
        if sets:
            sets.append("updated_at=?")
            vals.extend([time.time(), provider_id])
            self.db.execute(f"UPDATE providers SET {', '.join(sets)} WHERE id=?", tuple(vals))
        key = patch.get("api_key")
        if key and key != "****":
            KeyVault.save_secret(self.db, provider_id, self.vault, key)
        return True

    def delete(self, provider_id: str) -> bool:
        cur = self.db.execute("DELETE FROM providers WHERE id=?", (provider_id,))
        return cur.rowcount > 0

    def adapter(self, provider_id: str):
        spec = self.get(provider_id)
        if spec is None:
            return None
        # I4 / WP12：异步生成与 ComfyUI 走专用 adapter
        from app.providers.adapters.async_task import make_async_adapter
        return make_async_adapter(spec) or make_adapter(spec)

    # --- 导入导出（Key 永不出现在导出中） ---
    @staticmethod
    def _strip(d: dict) -> dict:
        # api_key 保留 "****" 占位（让导入方知道该 Provider 有 Key，但不覆盖），
        # 其它一切敏感字段直接剔除。
        out = {}
        for k, v in d.items():
            if k == "api_key":
                out[k] = "****" if v else ""
            elif k not in _SENSITIVE and not any(s in k.lower() for s in ("secret", "token")):
                out[k] = v
        return out

    def export_config(self) -> dict:
        return {"schema": "cw-providers/1", "providers": [self._strip(d) for d in self.list()]}

    def import_config(self, payload: dict) -> dict:
        created, skipped = [], []
        for p in payload.get("providers", []):
            if p.get("api_key") == "****":
                p = dict(p)
                p.pop("api_key", None)
            if self.get(p.get("id", "")):
                skipped.append(p.get("id"))
                continue
            created.append(self.create(p))
        return {"created": created, "skipped": skipped}
