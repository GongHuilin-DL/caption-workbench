export class ApiError extends Error {
  status: number
  detail?: string
  constructor(message: string, status: number, detail?: string) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, init)
  } catch (e) {
    throw new ApiError('无法连接后端服务', 0, String(e))
  }
  const text = await res.text()
  let body: any = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = text
  }
  if (!res.ok) {
    const d = body?.detail
    const msg = typeof d === 'string' ? d : d ? JSON.stringify(d) : `HTTP ${res.status}`
    throw new ApiError(msg, res.status, typeof body === 'string' ? body : JSON.stringify(body))
  }
  return body as T
}

export const http = {
  get: <T>(p: string) => request<T>(p),
  putJson: <T>(p: string, data: unknown) =>
    request<T>(p, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  postJson: <T>(p: string, data: unknown) =>
    request<T>(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  postForm: <T>(p: string, form: FormData) =>
    request<T>(p, { method: 'POST', body: form }),
  del: <T>(p: string) => request<T>(p, { method: 'DELETE' }),
}
