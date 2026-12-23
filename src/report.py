"""Draft report export (Phase 12).

Generates a clean, premium-looking report in Markdown or JSON from a draft
state + engine recommendations + archetype analysis. PDF/image export is left
optional and intentionally not implemented to avoid heavy dependencies.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .utils import now_iso


def build_report(
    *,
    patch: str,
    side: str,
    role: str,
    ally_picks: List[str],
    enemy_picks: List[str],
    bans: List[str],
    recommendations: List[Dict[str, Any]],
    archetype: Dict[str, Any],
    model_used: str,
    coach_personality: str = '',
    ollama_used: bool = False,
    ai_text: str = '',
) -> Dict[str, Any]:
    top = recommendations[0] if recommendations else {}
    return {
        'generatedAt': now_iso(),
        'patch': patch,
        'side': side,
        'role': role,
        'allyPicks': ally_picks,
        'enemyPicks': enemy_picks,
        'bans': bans,
        'bestPick': {
            'champion': top.get('champion', ''),
            'score': top.get('score', 0),
            'confidence': top.get('confidence', ''),
            'reasonLabel': top.get('reasonLabel', ''),
            'reasonType': top.get('reasonType', ''),
            'shortReason': top.get('shortReason', ''),
            'reasons': top.get('reasons', []),
            'warnings': top.get('warnings', []),
            'evidence': top.get('evidence', []),
            'scoreBreakdown': top.get('scoreBreakdown', {}),
        },
        'backupPicks': [
            {
                'champion': r.get('champion', ''),
                'score': r.get('score', 0),
                'confidence': r.get('confidence', ''),
                'reasonLabel': r.get('reasonLabel', ''),
            }
            for r in recommendations[1:5]
        ],
        'draftIdentity': archetype.get('allyArchetypes', []),
        'teamWeaknesses': archetype.get('allyWeaknesses', []),
        'enemyThreats': archetype.get('enemyThreats', []),
        'recommendedNeeds': archetype.get('recommendedNeeds', []),
        'evidenceAvailable': any(r.get('matchupCount', 0) > 0 for r in recommendations),
        'modelUsed': model_used,
        'coachPersonality': coach_personality,
        'ollamaUsed': ollama_used,
        'aiAnalysis': ai_text,
    }


def report_to_json(report: Dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False)


def report_to_markdown(report: Dict[str, Any]) -> str:
    best = report.get('bestPick', {})
    lines: List[str] = []
    lines.append('# League Draft Report')
    lines.append('')
    lines.append(f"- **Patch:** {report.get('patch', 'unknown')}")
    lines.append(f"- **Side / Role:** {report.get('side', '').upper()} / {report.get('role', '').upper()}")
    lines.append(f"- **Generated:** {report.get('generatedAt', '')}")
    lines.append(f"- **Engine:** Deterministic{' + Ollama' if report.get('ollamaUsed') else ''}"
                 + (f" ({report.get('coachPersonality')})" if report.get('coachPersonality') else ''))
    lines.append('')

    lines.append('## Best Pick')
    if best.get('champion'):
        lines.append(f"**{best['champion']}** - Score {best.get('score', 0)}/100 "
                     f"({best.get('confidence', '')} confidence) - {best.get('reasonLabel', '')}")
        if best.get('shortReason'):
            lines.append('')
            lines.append(best['shortReason'])
        if best.get('reasons'):
            lines.append('')
            lines.append('Why it works:')
            for reason in best['reasons']:
                lines.append(f"- {reason}")
        if best.get('warnings'):
            lines.append('')
            lines.append('Risks:')
            for warning in best['warnings']:
                lines.append(f"- {warning}")
        if best.get('evidence'):
            lines.append('')
            lines.append('Matchup evidence:')
            for ev in best['evidence']:
                lines.append(f"- {ev}")
        else:
            lines.append('')
            lines.append('_No confirmed matchup data. Recommendation is based on draft logic._')
    else:
        lines.append('_No recommendation generated._')

    backups = report.get('backupPicks', [])
    if backups:
        lines.append('')
        lines.append('## Backup Picks')
        for b in backups:
            lines.append(f"- **{b['champion']}** - {b.get('score', 0)}/100 "
                         f"({b.get('reasonLabel', '')})")

    lines.append('')
    lines.append('## Draft Identity')
    lines.append(f"- **Your comp:** {', '.join(report.get('draftIdentity', [])) or 'n/a'}")
    lines.append(f"- **Team weaknesses:** {', '.join(report.get('teamWeaknesses', [])) or 'none detected'}")
    lines.append(f"- **Enemy threats:** {', '.join(report.get('enemyThreats', [])) or 'none detected'}")
    lines.append(f"- **Priorities:** {', '.join(report.get('recommendedNeeds', [])) or 'none'}")

    lines.append('')
    lines.append('## Draft Board')
    lines.append(f"- **Allies:** {', '.join(report.get('allyPicks', [])) or 'none'}")
    lines.append(f"- **Enemies:** {', '.join(report.get('enemyPicks', [])) or 'none'}")
    lines.append(f"- **Bans:** {', '.join(report.get('bans', [])) or 'none'}")
    lines.append(f"- **Evidence available:** {'yes' if report.get('evidenceAvailable') else 'no (draft logic only)'}")

    if report.get('aiAnalysis'):
        lines.append('')
        lines.append('## AI Coach Analysis')
        lines.append(report['aiAnalysis'])

    return '\n'.join(lines)
