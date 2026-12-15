"use client";

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import type { FaqEntry } from "@/data/nova-catalog";

interface FaqAccordionProps {
  items: FaqEntry[];
  showFilters?: boolean;
}

const CATEGORIES: Array<"All" | FaqEntry["category"]> = [
  "All",
  "Installation",
  "Voice & Wake",
  "Privacy & Security",
  "Troubleshooting",
];

export function FaqAccordion({ items, showFilters = false }: FaqAccordionProps) {
  const [category, setCategory] = useState<"All" | FaqEntry["category"]>("All");
  const [openIndex, setOpenIndex] = useState<number | null>(0);

  const filtered =
    category === "All" ? items : items.filter((item) => item.category === category);

  return (
    <div>
      {showFilters && (
        <div className="mb-6 flex flex-wrap gap-2" role="tablist" aria-label="FAQ categories">
          {CATEGORIES.map((cat) => {
            const active = category === cat;
            return (
              <button
                key={cat}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => {
                  setCategory(cat);
                  setOpenIndex(0);
                }}
                className={`rounded-full px-3.5 py-1.5 text-xs font-medium transition ${
                  active
                    ? "border border-cyan-400/50 bg-cyan-400/15 text-cyan-200"
                    : "border border-white/10 bg-white/5 text-slate-300 hover:border-white/25 hover:text-white"
                }`}
              >
                {cat}
              </button>
            );
          })}
        </div>
      )}

      <div className="space-y-3">
        {filtered.map((item, idx) => {
          const isOpen = openIndex === idx;
          return (
            <div key={item.question} className="nova-glass rounded-2xl overflow-hidden">
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => setOpenIndex(isOpen ? null : idx)}
                className="flex w-full items-center justify-between gap-4 px-5 py-4 text-left transition hover:bg-white/[0.03]"
              >
                <div>
                  <span className="mb-1 block font-mono-code text-[11px] uppercase tracking-wider text-cyan-300/80">
                    {item.category}
                  </span>
                  <span className="text-sm font-semibold text-[#eef6ff] sm:text-base">
                    {item.question}
                  </span>
                </div>
                <ChevronDown
                  className={`h-5 w-5 shrink-0 text-cyan-300 transition-transform duration-200 ${
                    isOpen ? "rotate-180" : ""
                  }`}
                  aria-hidden="true"
                />
              </button>
              {isOpen && (
                <div className="border-t border-white/10 px-5 pb-4 pt-3 text-sm leading-relaxed text-slate-300">
                  {item.answer}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
