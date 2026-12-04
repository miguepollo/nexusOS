import { createContext, useContext } from "react";
import { api } from "../services/api";

export const RouteContext = createContext<(to: string) => void>(() => undefined);
export const ConfirmContext = createContext<(summary: string) => Promise<boolean>>(async () => false);

export function useNavigate() {
  return useContext(RouteContext);
}

export function useConfirm() {
  return useContext(ConfirmContext);
}

export function useConfirmed() {
  const confirm = useConfirm();
  return async function run<T>(
    action: string,
    target: string,
    summary: string,
    exec: (confirmationId: string) => Promise<T>,
    displaySummary?: string,
  ): Promise<T | null> {
    const accepted = await confirm(displaySummary ?? summary);
    if (!accepted) return null;
    const created = await api<{ id: string }>("/api/v1/confirmations", {
      method: "POST",
      body: JSON.stringify({ action, target, summary }),
    });
    await api(`/api/v1/confirmations/${created.id}/approve`, { method: "POST" });
    return exec(created.id);
  };
}
