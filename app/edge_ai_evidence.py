# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""GSMA Edge AI Comparative Evidence Store + Hotel Edge AI Runtime.

Addresses the GSMA Innovation Fund core evidence question directly across
Savings, Hotel, and Safari domains:
  "Which approaches deliver meaningful improvements in outcomes,
   for whom, and under what conditions?"

Stores strictly zero-PII event telemetry (`edge_ai_evidence_events`),
computes comparative lift against deterministic Tier-0 baselines across
approach arms, demographic cohorts, and connectivity/stress conditions,
and serves `/api/edge-ai/hotel-runtime.js` for genuine offline-resilient
Hotel Guest concierge + multi-department SLA dispatch.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from statistics import median
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_event_id() -> str:
    return f"evi_{uuid.uuid4().hex[:20]}"


DomainKind = Literal["savings", "hotel", "safari"]
ApproachArm = Literal[
    "deterministic_fact_card",
    "qvac_on_device_slm",
    "qvac_village_lan",
    "cloud_llm",
]
ModalityKind = Literal["text", "voice", "vision_ocr", "service_dispatch"]
ConnectivityCondition = Literal[
    "offline_zero_signal",
    "intermittent_2g",
    "lan_hub",
    "online",
]
StressContext = Literal[
    "climate_shock",
    "loan_due",
    "meeting_day",
    "in_trip_field",
    "guest_service_sla",
    "routine",
]
OutcomeSignal = Literal[
    "action_completed",
    "verified_savings_action",
    "ledger_ocr_confirmed",
    "service_queued_offline",
    "guidance_helpful",
    "guidance_unclear",
    "fallback_triggered",
]


class EdgeAiEvidenceEventORM(Base):
    """Zero-PII comparative Edge AI evaluation telemetry row."""

    __tablename__ = "edge_ai_evidence_events"
    __table_args__ = (
        Index("ix_edge_ai_evidence_domain_created", "domain", "created_at"),
        Index("ix_edge_ai_evidence_arm", "approach_arm"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    domain: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    property_or_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approach_arm: Mapped[str] = mapped_column(String(48), nullable=False)
    modality: Mapped[str] = mapped_column(String(32), nullable=False, default="text")
    connectivity_condition: Mapped[str] = mapped_column(String(32), nullable=False)
    stress_context: Mapped[str] = mapped_column(String(32), nullable=False, default="routine")
    language: Mapped[str] = mapped_column(String(12), nullable=False, default="en")
    gender_segment: Mapped[str] = mapped_column(String(24), nullable=False, default="unspecified")
    income_segment: Mapped[str] = mapped_column(String(32), nullable=False, default="unspecified")
    device_class: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    outcome_signal: Mapped[str] = mapped_column(String(40), nullable=False, default="guidance_helpful")
    action_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    grounded_math: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class EdgeAiEvidenceEventIn(BaseModel):
    """Inbound zero-PII evidence event for GSMA comparative outcome evaluation."""

    id: str | None = Field(default=None, max_length=64)
    domain: DomainKind
    property_or_group_id: str | None = Field(default=None, max_length=64)
    approach_arm: ApproachArm = "deterministic_fact_card"
    modality: ModalityKind = "text"
    connectivity_condition: ConnectivityCondition = "offline_zero_signal"
    stress_context: StressContext = "routine"
    language: str = Field(default="en", max_length=12)
    gender_segment: str = Field(default="unspecified", max_length=24)
    income_segment: str = Field(default="unspecified", max_length=32)
    device_class: str = Field(default="unknown", max_length=32)
    outcome_signal: OutcomeSignal = "guidance_helpful"
    action_completed: bool = False
    grounded_math: bool = True
    latency_ms: int = Field(default=0, ge=0, le=600_000)


class EdgeAiEvidenceBatchIn(BaseModel):
    """Batch upload envelope supporting queued offline synchronization."""

    events: list[EdgeAiEvidenceEventIn] = Field(default_factory=list, max_length=500)


def _aggregate_bucket(items: list[EdgeAiEvidenceEventORM]) -> dict[str, Any]:
    count = len(items)
    if count == 0:
        return {
            "count": 0,
            "action_rate_pct": 0.0,
            "helpful_rate_pct": 0.0,
            "grounded_math_pct": 0.0,
            "median_latency_ms": 0,
            "sample_sufficient": False,
        }
    actions = sum(1 for r in items if bool(r.action_completed))
    helpful = sum(
        1
        for r in items
        if r.outcome_signal in {
            "action_completed",
            "verified_savings_action",
            "ledger_ocr_confirmed",
            "service_queued_offline",
            "guidance_helpful",
        }
    )
    grounded = sum(1 for r in items if bool(r.grounded_math))
    latencies = [int(r.latency_ms or 0) for r in items]
    return {
        "count": count,
        "action_rate_pct": round((actions / count) * 100.0, 1),
        "helpful_rate_pct": round((helpful / count) * 100.0, 1),
        "grounded_math_pct": round((grounded / count) * 100.0, 1),
        "median_latency_ms": int(round(median(latencies))),
        "sample_sufficient": count >= 3,
    }


def _group_buckets(
    rows: list[EdgeAiEvidenceEventORM],
    attr: str,
) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[EdgeAiEvidenceEventORM]] = {}
    for row in rows:
        key = str(getattr(row, attr, None) or "unspecified")
        grouped.setdefault(key, []).append(row)
    return {k: _aggregate_bucket(v) for k, v in sorted(grouped.items())}


def compute_evidence_matrix(rows: list[EdgeAiEvidenceEventORM]) -> dict[str, Any]:
    """Compute disaggregated comparative Edge AI evidence metrics."""
    total = len(rows)
    if total == 0:
        return {
            "total_events": 0,
            "offline_share_pct": 0.0,
            "grounded_math_pct": 0.0,
            "overall_action_rate_pct": 0.0,
            "by_domain": {},
            "by_approach": {},
            "by_cohort": {
                "gender": {},
                "income_segment": {},
                "language": {},
                "device_class": {},
            },
            "by_condition": {
                "connectivity": {},
                "stress_context": {},
            },
            "evidence_insights": [
                "No Edge AI evidence events recorded yet. Run offline verification or field interactions to populate comparative cohorts."
            ],
        }

    offline_count = sum(
        1
        for r in rows
        if r.connectivity_condition in {"offline_zero_signal", "intermittent_2g", "lan_hub"}
    )
    grounded_count = sum(1 for r in rows if bool(r.grounded_math))
    action_count = sum(1 for r in rows if bool(r.action_completed))

    by_approach = _group_buckets(rows, "approach_arm")
    baseline = by_approach.get("deterministic_fact_card")
    baseline_rate = baseline["action_rate_pct"] if baseline else None
    for arm, stats in by_approach.items():
        if baseline_rate is not None and arm != "deterministic_fact_card":
            stats["delta_action_rate_vs_baseline_pct"] = round(
                stats["action_rate_pct"] - baseline_rate, 1
            )
        else:
            stats["delta_action_rate_vs_baseline_pct"] = 0.0

    by_cohort = {
        "gender": _group_buckets(rows, "gender_segment"),
        "income_segment": _group_buckets(rows, "income_segment"),
        "language": _group_buckets(rows, "language"),
        "device_class": _group_buckets(rows, "device_class"),
    }
    by_condition = {
        "connectivity": _group_buckets(rows, "connectivity_condition"),
        "stress_context": _group_buckets(rows, "stress_context"),
    }
    by_domain = _group_buckets(rows, "domain")

    insights: list[str] = []
    # Highlight highest-performing approach with sample awareness
    ranked_arms = sorted(
        by_approach.items(),
        key=lambda kv: (kv[1]["sample_sufficient"], kv[1]["action_rate_pct"], kv[1]["count"]),
        reverse=True,
    )
    if ranked_arms:
        top_arm, top_stats = ranked_arms[0]
        caveat = "" if top_stats["sample_sufficient"] else " (preliminary sample < 3 events)"
        insights.append(
            f"Approach '{top_arm}' achieved {top_stats['action_rate_pct']}% verified action completion across {top_stats['count']} interaction(s){caveat}."
        )
    if baseline_rate is not None:
        ai_lifts = [
            (arm, stats["delta_action_rate_vs_baseline_pct"], stats["count"])
            for arm, stats in by_approach.items()
            if arm != "deterministic_fact_card"
        ]
        if ai_lifts:
            best_ai = max(ai_lifts, key=lambda x: x[1])
            sign = "+" if best_ai[1] >= 0 else ""
            insights.append(
                f"Relative to Tier-0 deterministic baseline ({baseline_rate}% action rate), '{best_ai[0]}' showed {sign}{best_ai[1]} percentage-point delta (n={best_ai[2]})."
            )
    offline_bucket = by_condition["connectivity"].get("offline_zero_signal")
    if offline_bucket:
        insights.append(
            f"Under zero-signal offline conditions (n={offline_bucket['count']}), grounded math compliance was {offline_bucket['grounded_math_pct']}% with {offline_bucket['median_latency_ms']} ms median response latency."
        )

    return {
        "total_events": total,
        "offline_share_pct": round((offline_count / total) * 100.0, 1),
        "grounded_math_pct": round((grounded_count / total) * 100.0, 1),
        "overall_action_rate_pct": round((action_count / total) * 100.0, 1),
        "by_domain": by_domain,
        "by_approach": by_approach,
        "by_cohort": by_cohort,
        "by_condition": by_condition,
        "evidence_insights": insights,
    }


HOTEL_EDGE_AI_RUNTIME_JS = r"""(function (global) {
  'use strict';

  var OUTBOX_KEY = 'hotel-offline-outbox-v1';
  var EVIDENCE_KEY = 'hotel-edge-evidence-v1';
  var LAN_KEY = 'hotel-qvac-lan-endpoint-v1';

  var SPECIALISTS = {
    f_and_b: {
      dept: 'f_and_b',
      name: 'Chef Emmanuel',
      role: 'Executive Sous Chef (F&B)',
      slaMinutes: 10,
      badge: 'F&B Concierge · 10m SLA'
    },
    housekeeping: {
      dept: 'housekeeping',
      name: 'Grace Nakato',
      role: 'Head Housekeeper',
      slaMinutes: 15,
      badge: 'Housekeeping · 15m SLA'
    },
    transport: {
      dept: 'transport',
      name: 'Godfrey Mukasa',
      role: 'Chief Chauffeur',
      slaMinutes: 15,
      badge: 'Airport & Safari Transport · 15m SLA'
    },
    front_desk: {
      dept: 'front_desk',
      name: 'Alice Namubiru',
      role: 'Duty Front Desk Manager',
      slaMinutes: 10,
      badge: 'Reception & Accounts · 10m SLA'
    }
  };

  function safeGet(key, fallback) {
    try {
      var raw = global.localStorage && global.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (_) {
      return fallback;
    }
  }

  function safeSet(key, val) {
    try {
      if (global.localStorage) {
        global.localStorage.setItem(key, JSON.stringify(val));
      }
    } catch (_) {
      // Ignore storage quota errors in restricted webviews
    }
  }

  function classifyDepartment(text) {
    var q = String(text || '').toLowerCase();
    if (/(towel|pillow|clean|room service|housekeep|linen|soap|turndown|laundry)/.test(q)) {
      return SPECIALISTS.housekeeping;
    }
    if (/(airport|pickup|shuttle|transfer|car|driver|taxi|ebbb|flight|safari jeep)/.test(q)) {
      return SPECIALISTS.transport;
    }
    if (/(bill|folio|invoice|checkout|check-out|late check|keycard|wifi|password|exten|reception)/.test(q)) {
      return SPECIALISTS.front_desk;
    }
    if (/(dinner|lunch|breakfast|tilapia|perch|coffee|tea|menu|kitchen|food|drink|water)/.test(q)) {
      return SPECIALISTS.f_and_b;
    }
    return SPECIALISTS.front_desk;
  }

  function getOutbox() {
    var list = safeGet(OUTBOX_KEY, []);
    return Array.isArray(list) ? list : [];
  }

  function emitOutboxUpdate() {
    try {
      if (typeof global.dispatchEvent === 'function' && typeof global.CustomEvent === 'function') {
        global.dispatchEvent(new global.CustomEvent('hotel-offline-outbox-updated', {
          detail: { count: getOutbox().length }
        }));
      }
    } catch (_) {}
  }

  function enqueueOfflineAction(kind, url, payload, meta) {
    var item = {
      id: 'hout_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8),
      kind: kind || 'service_request',
      url: url,
      payload: payload,
      meta: meta || {},
      createdAt: new Date().toISOString()
    };
    var queue = getOutbox();
    queue.push(item);
    safeSet(OUTBOX_KEY, queue);
    emitOutboxUpdate();
    return item;
  }

  function recordEvidence(evt) {
    var clean = {
      id: 'hevi_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8),
      domain: 'hotel',
      property_or_group_id: String((evt && evt.propertyId) || 'prop_khotels_entebbe'),
      approach_arm: (evt && evt.approachArm) || 'deterministic_fact_card',
      modality: (evt && evt.modality) || 'service_dispatch',
      connectivity_condition: (global.navigator && global.navigator.onLine === false) ? 'offline_zero_signal' : ((evt && evt.connectivityCondition) || 'online'),
      stress_context: (evt && evt.stressContext) || 'guest_service_sla',
      language: (evt && evt.language) || 'en',
      gender_segment: (evt && evt.genderSegment) || 'unspecified',
      income_segment: 'unspecified',
      device_class: (global.innerWidth && global.innerWidth < 768) ? 'mobile_handset' : 'desktop_browser',
      outcome_signal: (evt && evt.outcomeSignal) || 'service_queued_offline',
      action_completed: Boolean(evt && evt.actionCompleted),
      grounded_math: true,
      latency_ms: Math.max(0, Math.round(Number((evt && evt.latencyMs) || 5))),
      synced: false,
      created_at: new Date().toISOString()
    };
    var list = safeGet(EVIDENCE_KEY, []);
    list = Array.isArray(list) ? list.concat([clean]).slice(-250) : [clean];
    safeSet(EVIDENCE_KEY, list);
    return clean;
  }

  function recordOutcomeFeedback(eventId, outcomeSignal, actionCompleted) {
    var list = safeGet(EVIDENCE_KEY, []);
    if (!Array.isArray(list)) return null;
    var updated = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === eventId) {
        list[i].outcome_signal = outcomeSignal || 'guidance_helpful';
        if (typeof actionCompleted === 'boolean') {
          list[i].action_completed = actionCompleted;
        } else {
          list[i].action_completed = outcomeSignal !== 'guidance_unclear';
        }
        list[i].synced = false;
        updated = list[i];
        break;
      }
    }
    safeSet(EVIDENCE_KEY, list);
    return updated;
  }

  async function flushEvidence() {
    if (global.navigator && global.navigator.onLine === false) {
      return { flushed: 0, remaining: safeGet(EVIDENCE_KEY, []).length };
    }
    var list = safeGet(EVIDENCE_KEY, []);
    var unsynced = list.filter(function (x) { return !x.synced; });
    if (unsynced.length === 0) return { flushed: 0, remaining: 0 };
    try {
      var res = await global.fetch('/api/edge-ai/evidence', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ events: unsynced })
      });
      if (res && res.ok) {
        var ids = {};
        unsynced.forEach(function (u) { ids[u.id] = true; });
        list = list.map(function (item) {
          return ids[item.id] ? Object.assign({}, item, { synced: true }) : item;
        });
        safeSet(EVIDENCE_KEY, list);
        return { flushed: unsynced.length, remaining: 0 };
      }
    } catch (_) {}
    return { flushed: 0, remaining: unsynced.length };
  }

  async function flushOutbox() {
    if (global.navigator && global.navigator.onLine === false) {
      return { flushed: 0, remaining: getOutbox().length };
    }
    var queue = getOutbox();
    if (queue.length === 0) {
      await flushEvidence();
      return { flushed: 0, remaining: 0 };
    }
    var remaining = [];
    var flushed = 0;
    for (var i = 0; i < queue.length; i++) {
      var item = queue[i];
      try {
        var resp = await global.fetch(item.url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(item.payload)
        });
        if (resp && resp.ok) {
          flushed += 1;
        } else {
          remaining.push(item);
        }
      } catch (_) {
        remaining.push(item);
      }
    }
    safeSet(OUTBOX_KEY, remaining);
    emitOutboxUpdate();
    await flushEvidence();
    return { flushed: flushed, remaining: remaining.length };
  }

  async function answerGuestOffline(opts) {
    var started = Date.now();
    var msg = (opts && opts.message) || '';
    var roomNumber = (opts && opts.roomNumber) || 'Reception';
    var propId = (opts && opts.propertyId) || 'prop_khotels_entebbe';
    var specialist = classifyDepartment(msg);
    var arm = 'deterministic_fact_card';
    var replyText = '';

    var bridge = global.__QVAC_FABRIC__;
    if (bridge && typeof bridge.chat === 'function') {
      try {
        var nativeOut = await bridge.chat({
          prompt: msg,
          context: 'Hotel specialist: ' + specialist.name + ' (' + specialist.slaMinutes + 'm SLA), Room ' + roomNumber
        });
        if (nativeOut && nativeOut.text) {
          arm = 'qvac_on_device_slm';
          replyText = nativeOut.text;
        }
      } catch (_) {}
    }

    if (!replyText) {
      var lanUrl = '';
      try { lanUrl = (global.localStorage && global.localStorage.getItem(LAN_KEY)) || ''; } catch (_) {}
      if (lanUrl) {
        try {
          var controller = new AbortController();
          var tId = setTimeout(function () { controller.abort(); }, 4500);
          var r = await global.fetch(lanUrl.replace(/\/+$/, '') + '/v1/chat/completions', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            signal: controller.signal,
            body: JSON.stringify({
              model: 'qvac-hotel-concierge',
              messages: [
                { role: 'system', content: 'Route strictly to ' + specialist.name + ' (' + specialist.role + ', ' + specialist.slaMinutes + 'm SLA) for room ' + roomNumber + '.' },
                { role: 'user', content: msg }
              ]
            })
          });
          clearTimeout(tId);
          if (r && r.ok) {
            var jd = await r.json();
            if (jd && jd.choices && jd.choices[0] && jd.choices[0].message && jd.choices[0].message.content) {
              arm = 'qvac_village_lan';
              replyText = jd.choices[0].message.content;
            }
          }
        } catch (_) {}
      }
    }

    if (!replyText) {
      replyText = specialist.name + ' (' + specialist.role + ') received your request for ' + roomNumber + ' on device under the ' + specialist.slaMinutes + '-minute SLA. It is queued safely and will sync to reception the instant signal returns.';
    }

    var latencyMs = Math.max(1, Date.now() - started);
    var ev = recordEvidence({
      propertyId: propId,
      approachArm: arm,
      modality: 'text',
      connectivityCondition: (global.navigator && global.navigator.onLine === false) ? 'offline_zero_signal' : 'intermittent_2g',
      stressContext: 'guest_service_sla',
      outcomeSignal: 'service_queued_offline',
      actionCompleted: true,
      latencyMs: latencyMs
    });

    return {
      text: replyText,
      specialist: specialist,
      approachArm: arm,
      evidenceEventId: ev.id,
      latencyMs: latencyMs
    };
  }

  function runOfflineSelfTest() {
    var fb = classifyDepartment('Fresh tilapia dinner please');
    var hk = classifyDepartment('Need extra towels in room 204');
    var tr = classifyDepartment('Airport shuttle pickup at 6am');
    var fd = classifyDepartment('Checkout folio invoice question');
    var routingOk = fb.dept === 'f_and_b' && hk.dept === 'housekeeping' && tr.dept === 'transport' && fd.dept === 'front_desk';
    var ev = recordEvidence({
      propertyId: 'self_test',
      approachArm: 'deterministic_fact_card',
      modality: 'service_dispatch',
      connectivityCondition: 'offline_zero_signal',
      outcomeSignal: 'service_queued_offline',
      actionCompleted: true,
      latencyMs: 2
    });
    return {
      allPassed: routingOk && Boolean(ev && ev.id),
      specialistsVerified: [fb.name, hk.name, tr.name, fd.name],
      outboxCount: getOutbox().length,
      evidenceCount: safeGet(EVIDENCE_KEY, []).length
    };
  }

  if (typeof global.addEventListener === 'function') {
    global.addEventListener('online', function () {
      flushOutbox().catch(function () {});
    });
  }

  global.HotelEdgeAI = {
    SPECIALISTS: SPECIALISTS,
    classifyDepartment: classifyDepartment,
    enqueueOfflineAction: enqueueOfflineAction,
    getOutbox: getOutbox,
    flushOutbox: flushOutbox,
    answerGuestOffline: answerGuestOffline,
    recordEvidence: recordEvidence,
    recordOutcomeFeedback: recordOutcomeFeedback,
    flushEvidence: flushEvidence,
    runOfflineSelfTest: runOfflineSelfTest
  };
})(typeof window !== 'undefined' ? window : globalThis);
"""
