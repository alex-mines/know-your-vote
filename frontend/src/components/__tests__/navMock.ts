import { vi } from "vitest";

export const router = { push: vi.fn(), replace: vi.fn() };
export const nav = { pathname: "/" };

export const navigationModule = {
  useRouter: () => router,
  usePathname: () => nav.pathname,
};

export function resetNav(pathname = "/") {
  router.push.mockReset();
  router.replace.mockReset();
  nav.pathname = pathname;
}
