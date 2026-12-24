let ctx: AudioContext | null = null

/** Short synthesised cues, so no audio files are needed. */
export function play(kind: 'pick' | 'ban' | 'tick' | 'done' | 'turn') {
  try {
    ctx ??= new AudioContext()
    if (ctx.state === 'suspended') void ctx.resume()
    const t = ctx.currentTime
    const tone = (freq: number, to: number, at: number, length: number, volume: number, type: OscillatorType) => {
      const osc = ctx!.createOscillator()
      const gain = ctx!.createGain()
      osc.type = type
      osc.frequency.setValueAtTime(freq, t + at)
      osc.frequency.exponentialRampToValueAtTime(to, t + at + length)
      gain.gain.setValueAtTime(0.0001, t + at)
      gain.gain.exponentialRampToValueAtTime(volume, t + at + 0.012)
      gain.gain.exponentialRampToValueAtTime(0.0001, t + at + length)
      osc.connect(gain).connect(ctx!.destination)
      osc.start(t + at)
      osc.stop(t + at + length + 0.02)
    }
    if (kind === 'pick') { tone(150, 52, 0, 0.34, 0.16, 'sine'); tone(620, 930, 0.02, 0.22, 0.035, 'triangle') }
    if (kind === 'ban') { tone(210, 70, 0, 0.24, 0.1, 'sawtooth'); tone(90, 45, 0.02, 0.26, 0.12, 'sine') }
    if (kind === 'tick') tone(900, 700, 0, 0.05, 0.02, 'sine')
    if (kind === 'turn') { tone(660, 660, 0, 0.18, 0.05, 'triangle'); tone(880, 880, 0.14, 0.32, 0.05, 'triangle') }
    if (kind === 'done') [392, 523, 659, 784].forEach((f, i) => tone(f, f, i * 0.09, 0.5, 0.04, 'triangle'))
  } catch { /* Audio is optional. */ }
}
