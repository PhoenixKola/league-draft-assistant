from __future__ import annotations

import re
import subprocess
import json
import time
from typing import Any, Dict, Optional, List

import requests

from .config import (
    COACH_PERSONALITIES,
    DEFAULT_COACH_PERSONALITY,
    OLLAMA_BASE_URL,
    OLLAMA_ENABLED,
    OLLAMA_KEEP_ALIVE,
    OLLAMA_MAIN_GPU,
    OLLAMA_MODEL,
    OLLAMA_MIN_GPU_PERCENT,
    OLLAMA_MODEL_PRESETS,
    OLLAMA_NUM_GPU,
    OLLAMA_REQUIRE_GPU,
    OLLAMA_TEMPERATURE,
    OLLAMA_TIMEOUT_SECONDS,
)


GPU_BLOCKED_WARNING = (
    'Ollama is connected, but this model is not running on GPU. '
    'AI Coach is paused because GPU-only mode is enabled. '
    'Use a smaller quantized model, free VRAM, or fix GPU drivers.'
)

GPU_VERIFY_FAILED_WARNING = (
    'Unable to verify Ollama GPU status. '
    'AI Coach is paused because GPU-only mode is enabled.'
)


class OllamaClient:
    def __init__(self):
        self.enabled = OLLAMA_ENABLED
        self.base_url = OLLAMA_BASE_URL.rstrip("/")
        self.model = OLLAMA_MODEL
        self.timeout = OLLAMA_TIMEOUT_SECONDS
        self.temperature = OLLAMA_TEMPERATURE
        # Parse keep_alive: if a non-negative integer is provided, use it in payloads.
        raw_keep = OLLAMA_KEEP_ALIVE
        try:
            self.keep_alive = int(raw_keep) if raw_keep is not None else None
        except Exception:
            # leave as None if invalid format
            self.keep_alive = None
        self.num_gpu = OLLAMA_NUM_GPU
        self.main_gpu = OLLAMA_MAIN_GPU
        self.require_gpu = OLLAMA_REQUIRE_GPU
        self.min_gpu_percent = OLLAMA_MIN_GPU_PERCENT
        self.personality = DEFAULT_COACH_PERSONALITY
        self.last_response_seconds: Optional[float] = None
        self._available: Optional[bool] = None
        self.last_processor_mode = 'Not checked'
        self.last_gpu_percent: Optional[int] = None
        self.last_block_reason = ''
        self._models_cache: List[str] = []
        self._models_cache_at = 0.0

    @property
    def runtime_status(self) -> Dict[str, Any]:
        return {
            'ollama_status': self.status,
            'model': self.model,
            'processor_mode': self.last_processor_mode,
            'gpu_percent': self.last_gpu_percent,
            'gpu_only_enabled': self.require_gpu,
            'blocked_reason': self.last_block_reason,
            'installed_models': self.installed_models(),
            'personality': self.personality,
            'response_seconds': self.last_response_seconds,
        }

    def set_model(self, model: str) -> None:
        if model and model != self.model:
            self.model = model
        self.last_processor_mode = 'Not checked'
        self.last_gpu_percent = None
        self.last_block_reason = ''

    def set_personality(self, personality: str) -> None:
        if personality in COACH_PERSONALITIES:
            self.personality = personality

    def set_model_preset(self, preset: str) -> None:
        data = OLLAMA_MODEL_PRESETS.get(preset)
        if data:
            self.set_model(data['model'])

    def set_gpu_required(self, required: bool) -> None:
        self.require_gpu = required
        self.last_processor_mode = 'Not checked'
        self.last_gpu_percent = None
        self.last_block_reason = ''

    def refresh_runtime_status(self) -> Dict[str, Any]:
        if not self.enabled:
            self.last_processor_mode = 'Disabled'
            self.last_gpu_percent = None
            self.last_block_reason = ''
            self._available = False
            return self.runtime_status

        self.check_available()
        if not self._available:
            self.last_processor_mode = 'Unavailable'
            self.last_gpu_percent = None
            self.last_block_reason = ''
            return self.runtime_status

        installed = self.installed_models()
        if installed and self.model not in installed:
            self.set_model(installed[0])
        elif not installed:
            self.last_processor_mode = 'No local model'
            self.last_gpu_percent = None
            self.last_block_reason = (
                'Ollama is connected, but no local models were found. '
                'Install one with `ollama pull llama3.1:8b` or choose an installed model.'
            )
            return self.runtime_status

        if self.require_gpu:
            self._verify_gpu_runtime()
            return self.runtime_status

        # Non-enforced mode: collect best-effort processor telemetry for display only.
        self._warm_load_model()
        processor_text = self._processor_from_ollama_ps()
        if processor_text is None:
            self.last_processor_mode = 'Telemetry unavailable'
            self.last_gpu_percent = None
            self.last_block_reason = ''
            return self.runtime_status

        parsed = self._parse_processor_status(processor_text)
        self.last_processor_mode = parsed['processor_mode']
        self.last_gpu_percent = parsed['gpu_percent']
        self.last_block_reason = ''
        return self.runtime_status

    def check_available(self) -> bool:
        if not self.enabled:
            self._available = False
            return False
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=5)
            self._available = resp.status_code == 200
        except Exception:
            self._available = False
        return self._available

    @property
    def status(self) -> str:
        if not self.enabled:
            return "disabled"
        if self._available is None:
            self.check_available()
        return "connected" if self._available else "unavailable"

    def _warm_load_model(self) -> bool:
        try:
            # Use the chat endpoint to warm-load the model and request keep-alive
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json={
                    'model': self.model,
                    'messages': [{"role": "system", "content": ""}],
                    'stream': False,
                        # only include keep_alive if it's a non-negative integer
                        **({'keep_alive': self.keep_alive} if isinstance(self.keep_alive, int) and self.keep_alive >= 0 else {}),
                    'options': {
                        'temperature': self.temperature,
                        'num_gpu': self.num_gpu,
                        'main_gpu': self.main_gpu,
                    },
                },
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                return True
            # try to extract error details for UI feedback
            try:
                err = resp.json().get('error', '')
            except Exception:
                err = resp.text or ''

            # If model not found, attempt to list installed models and suggest alternatives
            if 'not found' in err.lower() or ('model' in err.lower() and 'not' in err.lower()):
                suggestion = ''
                try:
                    installed = self.installed_models()
                    if installed:
                        # find candidates that match prefix or contain configured name
                        candidates = [m for m in installed if m and (m.upper().startswith(self.model.upper()) or self.model.upper() in m.upper())]
                        if not candidates:
                            candidates = installed
                        if candidates:
                            suggestion = f" Try setting `OLLAMA_MODEL` to one of: {', '.join(candidates[:5])}."
                except Exception:
                    suggestion = ''

                self.last_block_reason = (
                    f"Model '{self.model}' not found on Ollama. Pull it locally (e.g. `ollama pull {self.model}`) or set `OLLAMA_MODEL` to a model you have." + suggestion
                )
            elif err:
                self.last_block_reason = f"Ollama error while warming model: {err}"
            return False
        except Exception:
            return False

    def installed_models(self, force: bool = False) -> List[str]:
        if not self.enabled or self._available is False:
            return []
        now = time.time()
        if not force and self._models_cache and now - self._models_cache_at < 15:
            return self._models_cache
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=2)
            if resp.status_code == 200:
                data = resp.json()
                models = data.get('models', []) if isinstance(data, dict) else []
                names = [m.get('name') for m in models if isinstance(m, dict) and m.get('name')]
                if names:
                    self._models_cache = names
                    self._models_cache_at = now
                    return names
        except Exception:
            pass
        names = self._installed_models()
        self._models_cache = names
        self._models_cache_at = now
        return names

    def _installed_models(self) -> List[str]:
        """Return a best-effort list of installed model names from the Ollama CLI."""
        cmds = [
            ['ollama', 'list', '--json'],
            ['ollama', 'list', '-j'],
            ['ollama', 'list'],
        ]
        found: List[str] = []
        for cmd in cmds:
            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=6, check=False)
            except FileNotFoundError:
                return []
            except Exception:
                continue

            if result.returncode != 0:
                continue

            out = (result.stdout or '').strip()
            if not out:
                continue

            # Try JSON first
            try:
                parsed = json.loads(out)
                if isinstance(parsed, list):
                    for e in parsed:
                        if isinstance(e, dict):
                            name = e.get('name') or e.get('model') or e.get('id')
                            if name:
                                found.append(str(name))
                        else:
                            found.append(str(e))
                elif isinstance(parsed, dict):
                    for k in parsed.keys():
                        found.append(str(k))
                if found:
                    return found
            except Exception:
                # Text listing: extract token-like model names from each non-header line
                lines = [l.strip() for l in out.splitlines() if l.strip()]
                for line in lines:
                    if any(h in line.upper() for h in ('NAME', 'ID', 'SIZE', 'PROCESSOR', 'CONTEXT', 'UNTIL')):
                        continue
                    token = line.split()[0]
                    found.append(token)
                if found:
                    return found

        return found

    def _parse_processor_status(self, processor_text: str) -> Dict[str, Any]:
        text = (processor_text or '').strip()
        upper = text.upper()

        gpu_percent: Optional[int] = None
        cpu_percent: Optional[int] = None

        for pct_str, unit in re.findall(r'(\d+)\s*%\s*(GPU|CPU)', upper):
            pct = int(pct_str)
            if unit == 'GPU':
                gpu_percent = pct
            elif unit == 'CPU':
                cpu_percent = pct

        if gpu_percent is None:
            m = re.search(r'GPU\s*(\d+)\s*%', upper)
            if m:
                gpu_percent = int(m.group(1))
        if cpu_percent is None:
            m = re.search(r'CPU\s*(\d+)\s*%', upper)
            if m:
                cpu_percent = int(m.group(1))

        has_gpu = 'GPU' in upper
        has_cpu = 'CPU' in upper

        if gpu_percent is None and has_gpu and not has_cpu:
            gpu_percent = 100
        if gpu_percent is None and has_cpu and not has_gpu:
            gpu_percent = 0

        if gpu_percent is not None:
            if gpu_percent >= 100:
                mode = 'GPU'
            elif gpu_percent > 0:
                mode = f'Hybrid ({gpu_percent}% GPU)'
            else:
                mode = 'CPU'
        else:
            if has_gpu and not has_cpu:
                mode = 'GPU'
            elif has_cpu and not has_gpu:
                mode = 'CPU'
            elif has_cpu and has_gpu:
                mode = 'Hybrid'
            else:
                mode = 'Telemetry unavailable'

        return {
            'processor_mode': mode,
            'gpu_percent': gpu_percent,
            'cpu_percent': cpu_percent,
        }

    def _processor_from_ollama_ps(self) -> Optional[str]:
        # Try multiple invocations and formats. Prefer JSON output if available.
        cmds = [
            ['ollama', 'ps', '--json'],
            ['ollama', 'ps', '-j'],
            ['ollama', 'ps'],
        ]
        for cmd in cmds:
            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=6, check=False)
            except FileNotFoundError:
                # ollama CLI not available in PATH
                return None
            except Exception:
                continue

            if result.returncode != 0:
                # try next form
                continue

            out = (result.stdout or '').strip()
            if not out:
                continue

            # First try JSON parse (if --json or -j supported)
            try:
                parsed = json.loads(out)
                # parsed is expected to be a list of entries
                if isinstance(parsed, list) and parsed:
                    # try to find entry for our model
                    model_up = self.model.upper()
                    chosen = None
                    for ent in parsed:
                        # fields may vary; look for 'name'/'model' keys
                        text = ' '.join(str(v) for v in ent.values() if v is not None)
                        if model_up in text.upper():
                            chosen = ent
                            break
                    if chosen is None:
                        chosen = parsed[0]

                    # Try common processor fields
                    for key in ('processor', 'Processor', 'processors', 'runtime'):
                        if key in chosen:
                            return str(chosen[key])
                    # Fallback: stringify chosen record
                    return json.dumps(chosen)
            except Exception:
                # not JSON, fall through to text parsing
                pass

            # Text parsing: search lines for GPU/CPU patterns and prefer a row mentioning our model
            lines = [l for l in out.splitlines() if l.strip()]
            model_up = self.model.upper()
            candidate = None
            for line in lines:
                if model_up in line.upper():
                    candidate = line
                    break

            if candidate is None:
                # prefer first line that includes GPU or CPU
                for line in lines:
                    if 'GPU' in line.upper() or 'CPU' in line.upper():
                        candidate = line
                        break

            if candidate is None and lines:
                # fallback to last meaningful line
                candidate = lines[-1]

            if candidate:
                return candidate.strip()

        return None

    def _verify_gpu_runtime(self) -> bool:
        if not self.require_gpu:
            self.last_processor_mode = 'Not enforced'
            self.last_gpu_percent = None
            self.last_block_reason = ''
            return True

        if self._available is None:
            self.check_available()
        if not self._available:
            self.last_processor_mode = 'Unavailable'
            self.last_gpu_percent = None
            self.last_block_reason = 'Ollama is not connected.'
            return False

        # Attempt to warm-load the model and then poll `ollama ps` briefly
        warm_ok = self._warm_load_model()
        if not warm_ok and self.last_block_reason:
            # warm failed with a specific message (e.g. model not found) - surface it
            return False
        processor_text = None
        # give the model a short window to appear in `ollama ps`
        for _ in range(6):
            processor_text = self._processor_from_ollama_ps()
            if processor_text:
                break
            time.sleep(0.5)

        if processor_text is None:
            self.last_processor_mode = 'Telemetry unavailable'
            self.last_gpu_percent = None
            self.last_block_reason = GPU_VERIFY_FAILED_WARNING
            return False

        parsed = self._parse_processor_status(processor_text)
        self.last_processor_mode = parsed['processor_mode']
        self.last_gpu_percent = parsed['gpu_percent']

        if self.last_gpu_percent is None:
            self.last_block_reason = GPU_VERIFY_FAILED_WARNING
            return False

        if self.last_gpu_percent < self.min_gpu_percent:
            self.last_block_reason = GPU_BLOCKED_WARNING
            return False

        self.last_block_reason = ''
        return True

    def generate_draft_analysis(self, context: Dict[str, Any]) -> str:
        self.last_block_reason = ''
        if not self.enabled:
            return self._fallback_response(context)
        if self._available is None:
            self.check_available()
        if not self._available:
            return self._fallback_response(context)
        if not self._verify_gpu_runtime():
            return self.last_block_reason

        prompt = self._build_prompt(context)
        try:
            started = time.time()
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": self._system_prompt()},
                        {"role": "user", "content": prompt},
                    ],
                    "stream": False,
                        # only include keep_alive when it's a non-negative int
                        **({'keep_alive': self.keep_alive} if isinstance(self.keep_alive, int) and self.keep_alive >= 0 else {}),
                        "options": {
                        "temperature": self.temperature,
                        'num_gpu': self.num_gpu,
                        'main_gpu': self.main_gpu,
                    },
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            self.last_response_seconds = round(time.time() - started, 1)
            return data.get("message", {}).get("content", self._fallback_response(context))
        except Exception:
            return self._fallback_response(context)

    def _system_prompt(self) -> str:
        personality = COACH_PERSONALITIES.get(self.personality, COACH_PERSONALITIES[DEFAULT_COACH_PERSONALITY])
        return (
            "You are a premium League of Legends draft coach. "
            "You explain the recommendations provided by the deterministic draft engine. "
            f"Coaching style: {personality['style']} "
            "Use the selected draft intent, pick phase, lane opponent, and draft archetype as the frame for your explanation. "
            "You must not invent champions, matchup stats, win rates, counters, or patch data. "
            "You must not change, upgrade, or downgrade the engine's recommendation labels. "
            "If matchup evidence is missing, say that the recommendation is based on draft logic, not confirmed counter data. "
            "Be concise, confident, and useful. Use short paragraphs. No filler. No generic advice. "
            "Structure your response: 1) Best Pick 2) Why It Works 3) What It Answers "
            "4) Team Synergy 5) Risk To Watch 6) Backup Picks 7) Ban Suggestion 8) Confidence Level."
        )

    def _build_prompt(self, ctx: Dict[str, Any]) -> str:
        lines = [
            f"Patch: {ctx.get('patch', 'unknown')}",
            f"Role: {ctx.get('role', 'unknown')}",
            f"Draft intent: {ctx.get('draft_intent', 'balanced')}",
            f"Pick phase: {ctx.get('pick_phase', 'middle')}",
            f"Lane opponent: {ctx.get('lane_opponent', 'none')}",
            f"Ally picks: {', '.join(ctx.get('ally_picks', [])) or 'none'}",
            f"Enemy picks: {', '.join(ctx.get('enemy_picks', [])) or 'none'}",
            f"Bans: {', '.join(ctx.get('bans', [])) or 'none'}",
        ]

        archetype = ctx.get('archetype') or {}
        if archetype:
            if archetype.get('allyArchetypes'):
                lines.append(f"Ally draft identity: {', '.join(archetype['allyArchetypes'])}")
            if archetype.get('allyWeaknesses'):
                lines.append(f"Ally weaknesses: {', '.join(archetype['allyWeaknesses'])}")
            if archetype.get('enemyThreats'):
                lines.append(f"Enemy threats: {', '.join(archetype['enemyThreats'])}")
            if archetype.get('recommendedNeeds'):
                lines.append(f"Recommended needs: {', '.join(archetype['recommendedNeeds'])}")

        lines += ["", "Recommendations from the engine:"]

        for rec in ctx.get("recommendations", []):
            lines.append(f"\n  Champion: {rec['champion']}")
            lines.append(f"  Role: {rec['role']}")
            lines.append(f"  Score: {rec['score']}/100")
            lines.append(f"  Confidence: {rec['confidence']}")
            lines.append(f"  Type: {rec['reasonType']}")

            breakdown = rec.get("scoreBreakdown", {})
            if breakdown:
                parts = [f"{k}: {v}" for k, v in breakdown.items() if v > 0]
                lines.append(f"  Score breakdown: {', '.join(parts)}")

            evidence = rec.get("evidence", [])
            if evidence:
                for ev in evidence:
                    lines.append(f"  Evidence: {ev}")
            else:
                lines.append("  Evidence: No matchup data available")

            for w in rec.get("warnings", []):
                lines.append(f"  Warning: {w}")

        lines.extend([
            "",
            "Based on the above data, give a coaching-style analysis. "
            "Structure: 1) Best Pick 2) Why It Works 3) What It Answers 4) Team Synergy "
            "5) Risk To Watch 6) Backup Picks 7) Ban Suggestion 8) Confidence Level. "
            "Be honest about missing matchup data.",
        ])

        return "\n".join(lines)

    def _fallback_response(self, ctx: Dict[str, Any]) -> str:
        recs = ctx.get("recommendations", [])
        if not recs:
            return "No recommendations available for this draft state."

        top = recs[0]
        lines = [
            f"BEST PICK: {top['champion']}",
            f"Role: {top['role']}  |  Score: {top['score']}/100  |  Confidence: {top['confidence']}",
            "",
        ]

        type_labels = {
            "confirmed_counter": "This is a confirmed counter backed by matchup data.",
            "good_into": "This pick has favorable matchup evidence against the enemy draft.",
            "composition_fit": "This pick fits your team composition needs.",
            "synergy_pick": "This pick synergizes well with your existing picks.",
            "safe_blind": "This is a safe blind pick for this role.",
        }
        reason_type = top.get("reasonType", "composition_fit")
        lines.append(type_labels.get(reason_type, "Draft recommendation based on composition analysis."))
        lines.append("")

        breakdown = top.get("scoreBreakdown", {})
        if breakdown:
            top_factors = sorted(breakdown.items(), key=lambda x: x[1], reverse=True)[:3]
            factor_text = ", ".join(f"{k} ({v})" for k, v in top_factors if v > 0)
            if factor_text:
                lines.append(f"Key factors: {factor_text}")

        evidence = top.get("evidence", [])
        if evidence:
            lines.append(f"Evidence: {'; '.join(evidence)}")
        else:
            lines.append("Note: No matchup data available. Recommendation based on draft logic only.")

        warnings = top.get("warnings", [])
        if warnings:
            lines.append(f"Watch out: {'; '.join(warnings)}")

        if len(recs) > 1:
            lines.append("\nBACKUP PICKS:")
            for r in recs[1:4]:
                label = r.get("reasonType", "safe_blind").replace("_", " ").title()
                lines.append(f"  {r['champion']} (Score: {r['score']}, {label})")

        lines.extend(["", "[Deterministic analysis - AI model not available]"])
        return "\n".join(lines)
