export type SseStatus = 'connecting' | 'connected' | 'reconnecting' | 'offline'

export interface SseEvent {
  id: number
  topic: string
  entity_id: string | null
  type: string
  data: any
  ts: number
}

export class SseClient {
  private es: EventSource | null = null
  private attempt = 0
  private closedByUser = false
  private lastEventId = 0
  status: SseStatus = 'offline'
  onStatus?: (s: SseStatus) => void
  onHeartbeat?: () => void
  onEvent?: (ev: SseEvent) => void

  private setStatus(s: SseStatus) {
    this.status = s
    this.onStatus?.(s)
  }

  connect() {
    this.closedByUser = false
    this.open()
  }

  private open() {
    this.es?.close()
    this.setStatus(this.attempt === 0 ? 'connecting' : 'reconnecting')
    const es = new EventSource(`/api/events?since_id=${this.lastEventId}`)
    this.es = es

    es.onopen = () => {
      this.attempt = 0
      this.setStatus('connected')
    }
    es.onmessage = (e) => {
      const data = JSON.parse(e.data) as SseEvent
      if (e.lastEventId) this.lastEventId = data.id
      this.onEvent?.(data)
    }
    es.addEventListener('heartbeat', () => this.onHeartbeat?.())
    es.onerror = () => {
      es.close()
      if (this.closedByUser) return
      this.setStatus('reconnecting')
      const delay = Math.min(1000 * 2 ** this.attempt, 10000)
      this.attempt += 1
      setTimeout(() => {
        if (!this.closedByUser) this.open()
      }, delay)
    }
  }

  disconnect() {
    this.closedByUser = true
    this.es?.close()
    this.es = null
    this.setStatus('offline')
  }
}

export const sse = new SseClient()
