export type Role = 'top' | 'jungle' | 'mid' | 'adc' | 'support'
export type Side = 'blue' | 'red'
export type Kind = 'pick' | 'ban'
export type Mode = 'soloq' | 'tournament'

export const ROLES: Role[] = ['top', 'jungle', 'mid', 'adc', 'support']
export const ROLE_NAME: Record<Role, string> = { top: 'Top', jungle: 'Jungle', mid: 'Mid', adc: 'Bot', support: 'Support' }

export type Trait = 'magic' | 'physical' | 'frontline' | 'cc' | 'engage' | 'peel' | 'dive' | 'poke' | 'scaling' | 'early' | 'pick'

export interface Champion {
  key: number; name: string; title: string; tags: string[]; damage: 'magic' | 'physical' | 'mixed'; difficulty: number
  ranged: boolean; traits: Record<Trait, number>; roles: Role[]
  spells: { slot: string; name: string; icon: string; text: string }[]; tips: string[]; against: string[]
}

export interface Factor { key: string; label: string; points: number; detail: string }
export interface Suggestion {
  champion: number; role: Role; score: number; kind: string; confidence: 'high' | 'medium' | 'low'; factors: Factor[]
  reasons: string[]; risks: string[]; inPool: boolean; games: number; laneGames: number
  personal: { games: number; wins: number } | null
}
export interface BanSuggestion { champion: number; role: Role; score: number; reasons: string[]; presence: number; games: number }
export interface Composition {
  totals: Record<Trait, number>; projected: Record<Trait, number>; gaps: Partial<Record<Trait, number>>
  magicShare: number; tags: string[]; warnings: string[]; picks: number
}
export interface Lane { role: Role; blue: number; red: number; games: number; winRate: number | null; edge: number }
export interface Analysis {
  roles: Record<Side, Role[]>; picks: Suggestion[]; bans: BanSuggestion[]; comp: Record<Side, Composition>
  edge: number | null; hasData: boolean; matches: number; lanes: Lane[]
}

export interface Settings {
  role: Role; comfort_weight: number; coach_personality: string; ollama_mode: 'gpu' | 'best' | 'off'; ollama_model: string
  riot_region: string; riot_id: string; sound: boolean; motion: 'full' | 'reduced'; live_sync: boolean; auto_runes: boolean; onboarded: boolean
}
export interface PersonalStat { champion: number; role: Role; games: number; wins: number }
export interface DataStatus {
  total: number; builds: number; regions: Record<string, number>; tiers: Record<string, number>; patches: { patch: string; matches: number }[]
  patch: string; outdated: string[]; activePatches: string[]; activeMatches: number; laneMatchups: number; laneMatchups50: number; minimum: number; version: number
  keyState: 'none' | 'unchecked' | 'waiting' | 'ok' | 'rejected'
  collector: { running: boolean; stopping: boolean; error: string; added: number; scanned: number; regions: string[]; tier: string; elapsed: number }
}
export interface Bootstrap {
  patch: string; online: boolean | null; champions: Champion[]; settings: Settings; pool: Record<Role, number[]>
  personal: PersonalStat[]; session: unknown; intents: { id: string; label: string }[]
  personalities: { id: string; label: string; text: string }[]; regions: string[]; platforms: string[]; tiers: string[]; data: DataStatus
}
export interface MatchRow { champion: number; games: number; winRate: number; edge: number; role?: Role }
export interface ChampionDetail {
  champion: number; role: Role; roles: { role: Role; share: number }[]; games: number; winRate: number | null; pickRate: number | null
  banRate: number | null; curve: { games: number; winRate: number }[] | null; strong: MatchRow[]; weak: MatchRow[]; duos: MatchRow[]
}
export interface TierRow { champion: number; games: number; winRate: number; pickRate: number; strength: number }
export interface Backtest {
  ok: boolean; message?: string; trained?: number; tested?: number; accuracy?: number; margin?: number; baseline?: number
  logLoss?: number; baselineLogLoss?: number; confidentCount?: number; confidentAccuracy?: number | null
}
export interface LiveSlot { champion: number | null; hover: number | null; locked: boolean; role: Role | null; acting: string | null; me: boolean }
export interface LiveSession {
  side: Side; role: Role | null; turn: string | null; phase: string; timeLeft: number
  blue: (LiveSlot | null)[]; red: (LiveSlot | null)[]; bans: Record<Side, (number | null)[]>
}
export interface Live { state: 'offline' | 'idle' | 'drafting'; session?: LiveSession; settled?: { count: number; champion?: number; result?: 'win' | 'loss' } }

export interface Rune { id: number; name: string; text: string }
export interface Gear {
  items: Record<number, { name: string; gold: number; text: string }>; spells: Record<number, { name: string; text: string }>
  trees: { id: number; name: string; rows: Rune[][] }[]; shards: Rune[][]
}
export interface RunePage { primary: number; sub: number; perks: number[]; games: number; share: number; winRate: number; foeGames: number; foeWins: number }
export interface Build {
  champion: number; role: Role; dataRole: Role; games: number; winRate: number | null; ready: boolean
  threats: { label: string; text: string }[]
  lane: { champion: number; games: number; winRate: number | null; edge: number; notes: string[]; against: string[] } | null
  runes?: RunePage[]; spells?: { ids: number[]; share: number; winRate: number }[]
  skills?: { max: string; start: string; levels: string | null; share: number; games: number } | null
  start?: { item: number; count: number }[]; core?: { item: number; share: number; minute: number | null }[]
  boots?: { item: number; share: number }[]; situational?: { item: number; share: number; reason: string }[]; supportItem?: number | null
}
