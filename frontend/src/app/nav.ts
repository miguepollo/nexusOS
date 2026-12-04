export const NAV = [
  { href: "/", id: "overview", label: "Overview", icon: "grid" },
  { href: "/hardware", id: "hardware", label: "Hardware", icon: "cpu" },
  { href: "/system", id: "system", label: "System", icon: "terminal" },
  { href: "/network", id: "network", label: "Network", icon: "network" },
  { href: "/security", id: "security", label: "Security", icon: "shield" },
  { href: "/ai", id: "ai", label: "AI", icon: "spark" },
  { href: "/voice", id: "voice", label: "Voice", icon: "mic" },
  { href: "/game", id: "game", label: "Game", icon: "gamepad" },
  { href: "/research", id: "research", label: "Research", icon: "book" },
  { href: "/media", id: "media", label: "Media", icon: "clapper" },
  { href: "/settings", id: "settings", label: "Settings", icon: "sliders" },
] as const;

export type IconName = (typeof NAV)[number]["icon"];

export function titleFor(path: string): string {
  return NAV.find((item) => item.href === path)?.label ?? "NEXUS";
}
