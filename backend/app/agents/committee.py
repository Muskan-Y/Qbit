"""Multi-Agent Investment Committee (LangGraph fan-out / fan-in):

    evidence -> ┬-> Bull Agent    ┬-> Judge Agent -> END
                ├-> Bear Agent    ┤
                ├-> Neutral Agent ┤
                └-> Risk Agent    ┘
"""

from __future__ import annotations

import json
import logging
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents import prompts
from app.agents.report import evidence_pack
from app.config import get_settings
from app.models import Document
from app.services.llm import get_llm

logger = logging.getLogger(__name__)

Level = Literal["low", "medium", "high"]
Recommendation = Literal["Strong Buy", "Buy", "Neutral", "Sell", "Strong Sell"]


class CaseMemo(BaseModel):
    thesis: str = Field(description="One-paragraph thesis")
    key_points: list[str] = Field(description="3-6 evidence-backed points with figures")
    confidence: int = Field(description="0-100 confidence in this case given the evidence")


class RiskItem(BaseModel):
    level: Level
    evidence: str


class RiskMemo(BaseModel):
    overall_risk: Level
    debt_risk: RiskItem
    regulatory_risk: RiskItem
    litigation_risk: RiskItem
    other_risks: list[str]


class Verdict(BaseModel):
    recommendation: Recommendation
    confidence: int = Field(description="0-100")
    rationale: str
    decisive_factors: list[str]
    key_dissent: str


class CommitteeState(TypedDict, total=False):
    evidence: str
    bull: dict
    bear: dict
    neutral: dict
    risk: dict
    verdict: dict


def _content(evidence: str, task: str, extra: str = "") -> list[dict]:
    # Evidence first with a cache breakpoint so all five agents reuse the same cached prefix.
    return [
        {"type": "text", "text": f"<evidence_pack>\n{evidence}\n</evidence_pack>", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": f"{extra}\n\n{task}".strip()},
    ]


def _member(key: str, task: str, model: type[BaseModel]):
    def node(state: CommitteeState) -> CommitteeState:
        result = get_llm().structured(system=prompts.COMMITTEE_SYSTEM, content=_content(state["evidence"], task),
                                      output_model=model, effort="medium")
        return {key: result.model_dump()}
    node.__name__ = f"{key}_agent"
    return node


def judge_node(state: CommitteeState) -> CommitteeState:
    memos = json.dumps({k: state[k] for k in ("bull", "bear", "neutral", "risk")}, indent=1)
    result = get_llm().structured(
        system=prompts.COMMITTEE_SYSTEM,
        content=_content(state["evidence"], prompts.JUDGE_TASK, f"<committee_memos>\n{memos}\n</committee_memos>"),
        output_model=Verdict,
        effort=get_settings().analysis_effort,
    )
    v = result.model_dump()
    v["confidence"] = max(0, min(100, v["confidence"]))
    return {"verdict": v}


def build_committee_graph():
    g = StateGraph(CommitteeState)
    g.add_node("bull", _member("bull", prompts.BULL_TASK, CaseMemo))
    g.add_node("bear", _member("bear", prompts.BEAR_TASK, CaseMemo))
    g.add_node("neutral", _member("neutral", prompts.NEUTRAL_TASK, CaseMemo))
    g.add_node("risk", _member("risk", prompts.RISK_TASK, RiskMemo))
    g.add_node("judge", judge_node)
    for n in ("bull", "bear", "neutral", "risk"):
        g.add_edge(START, n)
    g.add_edge(["bull", "bear", "neutral", "risk"], "judge")
    g.add_edge("judge", END)
    return g.compile()


def rule_based_committee(doc: Document) -> dict:
    """Deterministic stand-in when Claude is not configured."""
    a = doc.analysis or {}
    health = (a.get("health") or {}).get("score") or 50
    trend = (a.get("growth", {}).get("revenue") or {}).get("trend")
    score = health + {"positive": 10, "negative": -10, "volatile": -5}.get(trend, 0)
    rec: Recommendation = ("Strong Buy" if score >= 85 else "Buy" if score >= 70 else "Neutral" if score >= 45
                           else "Sell" if score >= 30 else "Strong Sell")
    flags = (a.get("health") or {}).get("flags", [])
    return {
        "mode": "rule-based",
        "bull": {"thesis": f"Revenue trend {trend}; health score {health}.", "key_points": [], "confidence": 50},
        "bear": {"thesis": "; ".join(flags) or "No major red flags in extracted data.", "key_points": flags,
                 "confidence": 50},
        "neutral": {"thesis": "Rule-based assessment from extracted financials only.", "key_points": [],
                    "confidence": 50},
        "risk": {"overall_risk": "high" if len(flags) >= 2 else "medium" if flags else "low",
                 "debt_risk": {"level": "high" if any("leverage" in f.lower() or "debt" in f.lower() for f in flags)
                               else "low", "evidence": "; ".join(flags) or "n/a"},
                 "regulatory_risk": {"level": "medium", "evidence": "Not assessed without LLM"},
                 "litigation_risk": {"level": "medium", "evidence": "Not assessed without LLM"},
                 "other_risks": []},
        "verdict": {"recommendation": rec, "confidence": 40,
                    "rationale": "Heuristic score from financial health and revenue trend (LLM disabled).",
                    "decisive_factors": [f"Health score {health}", f"Revenue trend {trend}"],
                    "key_dissent": "Qualitative factors not evaluated."},
    }


_graph = None


def run_committee(doc: Document) -> dict:
    global _graph
    if not get_llm().enabled:
        return rule_based_committee(doc)
    if _graph is None:
        _graph = build_committee_graph()
    evidence, _ = evidence_pack(doc)
    state = _graph.invoke({"evidence": evidence})
    return {"mode": "llm", **{k: state[k] for k in ("bull", "bear", "neutral", "risk", "verdict")}}
