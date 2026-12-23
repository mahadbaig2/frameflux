"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Activity,
  Bot,
  ChevronLeft,
  ChevronRight,
  Cpu,
  LayoutDashboard,
  Menu,
  MonitorPlay,
  Radio,
  Search,
  Settings,
  X,
} from "lucide-react";
import { useAuth } from "@/components/auth/AuthGate";
import { api, type ApiReadiness } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/warehouse", label: "Warehouse Search", icon: Search },
  { href: "/monitor", label: "Live Monitor", icon: MonitorPlay },
  { href: "/streams", label: "Streams", icon: Radio },
  { href: "/events", label: "Events", icon: Activity },
  { href: "/search", label: "Visual Memory", icon: Search },
  { href: "/assistant", label: "Assistant", icon: Bot },
  { href: "/pipelines", label: "Pipelines & Rules", icon: Cpu },
  { href: "/settings", label: "Settings", icon: Settings },
];

function FrameFluxLogo() {
  return (
    <svg
      width="28"
      height="28"
      viewBox="0 0 28 28"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect
        x="2"
        y="2"
        width="24"
        height="24"
        rx="6"
        fill="#10151B"
        stroke="#2DD4BF"
        strokeWidth="1.5"
      />
      <path
        d="M8 9H20M8 14H16M8 9V19"
        stroke="#2DD4BF"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="19" cy="18" r="2.2" fill="#34D399" />
    </svg>
  );
}

export function AppShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [health, setHealth] = useState<ApiReadiness | null>(null);
  const [online, setOnline] = useState(false);
  const { principal, logout } = useAuth();

  useEffect(() => {
    let active = true;
    async function poll() {
      try {
        const res = await api.getReadiness();
        if (active) {
          setHealth(res);
          setOnline(res.status === "ready");
        }
      } catch {
        if (active) {
          setHealth(null);
          setOnline(false);
        }
      }
    }
    void poll();
    const id = setInterval(poll, 6000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  return (
    <div className="flex min-h-screen bg-[#090C10] text-[#F0F4F8]">
      {/* Desktop Sidebar */}
      <aside
        className={`hidden md:flex flex-col border-r border-[#252D38] bg-[#10151B] transition-all duration-200 ${
          collapsed ? "w-16" : "w-60"
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-[#252D38] px-3.5">
          <Link href="/" className="flex items-center gap-2.5 overflow-hidden">
            <FrameFluxLogo />
            {!collapsed && (
              <span className="text-sm font-semibold tracking-tight text-[#F0F4F8]">
                FrameFlux
              </span>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="rounded p-1 text-[#94A3B8] hover:bg-[#151B23] hover:text-[#F0F4F8]"
          >
            {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
          </button>
        </div>

        <nav className="flex-1 space-y-1 p-2" aria-label="Primary">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-3 rounded-md px-2.5 py-2 text-xs font-medium transition-colors ${
                  active
                    ? "bg-[#151B23] text-[#2DD4BF] border border-[#252D38]"
                    : "text-[#94A3B8] hover:bg-[#151B23]/70 hover:text-[#F0F4F8] border border-transparent"
                }`}
              >
                <Icon size={16} className="shrink-0" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-[#252D38] p-3 text-xs">
          <div className="flex items-center gap-2">
            <span
              className={`h-2 w-2 rounded-full ${
                online ? "bg-[#34D399]" : "bg-[#FBBF24]"
              }`}
            />
            {!collapsed && (
              <span className="text-[#94A3B8] truncate">
                {online ? "Engine ready" : "Connecting…"}
              </span>
            )}
          </div>
          {!collapsed && health && (
            <div className="mt-1.5 font-mono-telemetry text-[11px] text-[#64748B]">
              DB: {health.database} · LK: {health.livekit === "configured" ? "configured" : "off"}
            </div>
          )}
          {!collapsed && principal && (
            <div className="mt-2 flex items-center justify-between gap-2 border-t border-[#252D38] pt-2">
              <span className="truncate text-[11px] text-[#CBD5E1]">
                {principal.username} ({principal.role})
              </span>
              <button
                type="button"
                onClick={() => void logout()}
                className="rounded border border-[#252D38] px-2 py-0.5 text-[11px] text-[#94A3B8] hover:text-[#F0F4F8]"
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/60"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 flex w-64 flex-col border-r border-[#252D38] bg-[#10151B]">
            <div className="flex h-14 items-center justify-between border-b border-[#252D38] px-4">
              <div className="flex items-center gap-2.5">
                <FrameFluxLogo />
                <span className="text-sm font-semibold">FrameFlux</span>
              </div>
              <button
                type="button"
                aria-label="Close navigation"
                onClick={() => setMobileOpen(false)}
                className="rounded p-1 text-[#94A3B8]"
              >
                <X size={18} />
              </button>
            </div>
            <nav className="flex-1 space-y-1 p-2">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileOpen(false)}
                    className={`flex items-center gap-3 rounded-md px-3 py-2.5 text-sm font-medium ${
                      active
                        ? "bg-[#151B23] text-[#2DD4BF]"
                        : "text-[#94A3B8] hover:text-[#F0F4F8]"
                    }`}
                  >
                    <Icon size={16} />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-14 flex-wrap items-center justify-between gap-3 border-b border-[#252D38] bg-[#10151B]/80 px-4 py-2.5 backdrop-blur">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation"
              onClick={() => setMobileOpen(true)}
              className="rounded border border-[#252D38] p-1.5 text-[#94A3B8] md:hidden"
            >
              <Menu size={18} />
            </button>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-[#F0F4F8]">
                {title}
              </h1>
              {subtitle && (
                <p className="text-xs text-[#94A3B8]">{subtitle}</p>
              )}
            </div>
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>

        <main className="flex-1 p-4 md:p-5">{children}</main>
      </div>
    </div>
  );
}
