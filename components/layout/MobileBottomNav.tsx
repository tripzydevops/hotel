"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { LayoutDashboard, CalendarDays, Scale, FileText } from "lucide-react";

const TABS = [
  { href: "/dashboard", label: "Özet", icon: LayoutDashboard },
  { href: "/analysis/calendar", label: "Takvim", icon: CalendarDays },
  { href: "/analysis/parity", label: "Parite", icon: Scale },
  { href: "/reports", label: "Raporlar", icon: FileText },
];

export default function MobileBottomNav() {
  const pathname = usePathname() || "";

  return (
    <nav
      aria-label="Mobil navigasyon"
      className="md:hidden fixed bottom-0 inset-x-0 z-40 border-t border-[var(--glass-border)] bg-[var(--deep-ocean)]/95 backdrop-blur-xl pb-[env(safe-area-inset-bottom)]"
    >
      <div className="grid grid-cols-4 h-16">
        {TABS.map(({ href, label, icon: Icon }) => {
          const active =
            pathname === href ||
            (href !== "/dashboard" && pathname.startsWith(href));
          return (
            <Link
              key={href}
              href={href}
              className={`flex flex-col items-center justify-center gap-1 text-[11px] font-medium transition-colors ${
                active
                  ? "text-[var(--soft-gold)]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Icon className="w-5 h-5" strokeWidth={active ? 2.2 : 1.75} />
              <span>{label}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
