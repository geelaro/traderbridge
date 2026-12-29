import type { MouseEvent } from "react";

export const routeChange = "traderbridge:navigate";

// Opt in only dashboard links. Keep native handling for downloads, anchors,
// external sites, and opening a separate tab.
export function followLink(event: MouseEvent<HTMLAnchorElement>) {
  const link = event.currentTarget;
  if (event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey ||
      event.metaKey || event.shiftKey || link.target || link.hasAttribute("download") ||
      link.origin !== location.origin || link.hash) return;
  event.preventDefault();
  navigate(link.href);
}

export function navigate(href: string) {
  const url = new URL(href, location.href);
  if (url.href === location.href || url.origin !== location.origin || url.hash) {
    location.assign(url.href);
    return;
  }
  history.replaceState({...history.state, dashboardScroll: window.scrollY}, "", location.href);
  history.pushState({}, "", url);
  window.dispatchEvent(new Event(routeChange));
}
