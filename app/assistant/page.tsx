"use client";

import { useState } from "react";
import { Bot, Send } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { api } from "@/lib/api";

export default function AssistantPage() {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<{
    answer: string;
    citations: Array<{
      event_id: string;
      source_name: string;
      object_class: string;
      event_type: string;
      offset_s: number;
      confidence_max: number;
      committed_at: string | null;
    }>;
    uncertainty: string;
    observations_count: number;
  } | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim()) return;
    setLoading(true);
    try {
      setResponse(await api.askAssistant(question.trim()));
    } finally {
      setLoading(false);
    }
  }

  return (
    <AppShell
      title="Video Assistant"
      subtitle="Evidence-grounded retrieval Q&A with explicit uncertainty and abstention"
    >
      <div className="max-w-3xl space-y-4">
        <form onSubmit={submit} className="flex gap-2">
          <input
            type="text"
            placeholder="Ask about recorded observations (e.g. When was a car visible?)"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            className="flex-1 rounded-md border border-[#252D38] bg-[#10151B] px-3 py-2 text-xs text-[#F0F4F8]"
          />
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#2DD4BF] px-4 py-2 text-xs font-semibold text-[#090C10]"
          >
            <Send size={14} /> {loading ? "Querying…" : "Ask"}
          </button>
        </form>

        {response && (
          <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-medium text-[#2DD4BF]">
                <Bot size={15} /> Grounded Response
              </div>
              <span className="rounded bg-[#151B23] px-2 py-0.5 font-mono-telemetry text-[10px] text-[#94A3B8] border border-[#252D38]">
                {response.uncertainty}
              </span>
            </div>
            <p className="text-sm leading-relaxed text-[#F0F4F8]">{response.answer}</p>

            {response.citations.length > 0 && (
              <div className="border-t border-[#252D38] pt-3 space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Supporting Event Citations ({response.citations.length})
                </div>
                {response.citations.map((c) => (
                  <div
                    key={c.event_id}
                    className="flex items-center justify-between rounded border border-[#252D38] bg-[#151B23] px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="capitalize font-medium">{c.object_class}</span>{" "}
                      <span className="text-[#94A3B8]">({c.event_type})</span>
                    </div>
                    <div className="font-mono-telemetry text-[#94A3B8]">
                      {c.source_name} · {c.offset_s}s · {Math.round(c.confidence_max * 100)}%
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}
      </div>
    </AppShell>
  );
}
