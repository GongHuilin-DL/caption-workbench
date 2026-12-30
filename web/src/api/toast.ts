interface MessageApiLike {
  success(m: string): void
  error(m: string): void
  info(m: string): void
  warning(m: string): void
}

let api: MessageApiLike | null = null

export function registerToast(a: MessageApiLike) {
  api = a
}

export const toast = {
  success: (m: string) => api?.success(m),
  info: (m: string) => api?.info(m),
  warning: (m: string) => api?.warning(m),
  error: (m: string, detail?: string) => {
    api?.error(detail ? `${m}（详情见控制台）` : m)
    if (detail) console.error('[toast]', m, detail)
  },
}
