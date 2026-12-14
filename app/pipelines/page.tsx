"use client";

import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import {
  api,
  type ApiAutomationRule,
  type ApiModelInfo,
  type ApiPipelinePreset,
} from "@/lib/api";

export default function PipelinesAndRulesPage() {
  const [models, setModels] = useState<ApiModelInfo[]>([]);
  const [pipelines, setPipelines] = useState<ApiPipelinePreset[]>([]);
  const [rules, setRules] = useState<ApiAutomationRule[]>([]);
  const [ruleName, setRuleName] = useState("");
  const [eventType, setEventType] = useState("object_appeared");
  const [objectClass, setObjectClass] = useState("");
  const [error, setError] = useState("");

  async function refresh() {
    try {
      const [m, p, r] = await Promise.all([
        api.listModels(),
        api.listPipelines(),
        api.listRules(),
      ]);
      setModels(m);
      setPipelines(p);
      setRules(r);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load pipelines");
    }
  }

  useEffect(() => {
    let active = true;
    Promise.all([api.listModels(), api.listPipelines(), api.listRules()])
      .then(([m, p, r]) => {
        if (!active) return;
        setModels(m);
        setPipelines(p);
        setRules(r);
        setError("");
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load pipelines");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  async function createRule(e: React.FormEvent) {
    e.preventDefault();
    if (!ruleName.trim()) return;
    try {
      await api.createRule({
        name: ruleName.trim(),
        event_type: eventType,
        object_class: objectClass.trim() || undefined,
        action_type: "internal_notification",
        cooldown_sec: 10,
      });
      setRuleName("");
      setObjectClass("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create rule");
    }
  }

  return (
    <AppShell
      title="Pipelines & Automation Rules"
      subtitle="Model capabilities, versioned presets, and trigger-condition-action rules"
    >
      {error && (
        <div role="alert" className="mb-4 rounded-md border border-[#F87171]/40 bg-[#F87171]/10 px-3 py-2 text-xs text-[#F87171]">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Models */}
        <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-3">
          <h2 className="text-sm font-medium">Detector Adapters</h2>
          <div className="space-y-2">
            {models.map((m) => (
              <div key={m.id} className="rounded-md border border-[#252D38] bg-[#151B23] p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#F0F4F8]">{m.name}</span>
                  <span
                    className={`rounded px-2 py-0.5 font-mono-telemetry text-[10px] ${
                      m.available
                        ? "bg-[#34D399]/15 text-[#34D399]"
                        : "bg-[#FBBF24]/15 text-[#FBBF24]"
                    }`}
                  >
                    {m.available ? "AVAILABLE" : "UNAVAILABLE"}
                  </span>
                </div>
                <div className="mt-1 font-mono-telemetry text-[11px] text-[#94A3B8]">
                  {m.id} · {m.device} · {m.license}
                </div>
                <div className="mt-1 text-[11px] text-[#64748B]">{m.reason}</div>
              </div>
            ))}
          </div>
        </section>

        {/* Presets */}
        <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-3">
          <h2 className="text-sm font-medium">Pipeline Presets</h2>
          <div className="space-y-2">
            {pipelines.map((p) => (
              <div key={p.id} className="rounded-md border border-[#252D38] bg-[#151B23] p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#F0F4F8]">{p.name}</span>
                  <span className="font-mono-telemetry text-[11px] text-[#2DD4BF]">
                    rev {p.revision}
                  </span>
                </div>
                <p className="mt-1 text-[#94A3B8]">{p.description}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Automation Rules */}
        <section className="lg:col-span-2 rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-4">
          <h2 className="text-sm font-medium">Event Automation Rules</h2>
          <form onSubmit={createRule} className="flex flex-wrap gap-2">
            <input
              type="text"
              required
              placeholder="Rule name (e.g. Notify on person)"
              value={ruleName}
              onChange={(e) => setRuleName(e.target.value)}
              className="flex-1 min-w-[180px] rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs"
            />
            <select
              value={eventType}
              onChange={(e) => setEventType(e.target.value)}
              className="rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs"
            >
              <option value="object_appeared">object_appeared</option>
              <option value="object_entered_zone">object_entered_zone</option>
              <option value="object_crossed_line">object_crossed_line</option>
            </select>
            <input
              type="text"
              placeholder="Class filter (optional)"
              value={objectClass}
              onChange={(e) => setObjectClass(e.target.value)}
              className="w-36 rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs"
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1 rounded bg-[#2DD4BF] px-3 py-1.5 text-xs font-semibold text-[#090C10]"
            >
              <Plus size={14} /> Add Rule
            </button>
          </form>

          <div className="divide-y divide-[#252D38]">
            {rules.length === 0 ? (
              <p className="py-4 text-xs text-[#64748B]">No automation rules configured.</p>
            ) : (
              rules.map((r) => (
                <div key={r.id} className="flex items-center justify-between py-2.5 text-xs">
                  <div>
                    <span className="font-medium text-[#F0F4F8]">{r.name}</span>{" "}
                    <span className="font-mono-telemetry text-[#2DD4BF]">
                      [{r.event_type}{r.object_class ? `:${r.object_class}` : ""}]
                    </span>
                  </div>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => void api.toggleRule(r.id, !r.enabled).then(refresh)}
                      className={`rounded px-2 py-0.5 font-mono-telemetry text-[10px] ${
                        r.enabled ? "bg-[#34D399]/15 text-[#34D399]" : "bg-[#151B23] text-[#94A3B8]"
                      }`}
                    >
                      {r.enabled ? "ENABLED" : "DISABLED"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void api.deleteRule(r.id).then(refresh)}
                      className="text-[#F87171]"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </AppShell>
  );
}
