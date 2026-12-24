"use client";
import { createContext, useContext } from "react";

// Supplied by the training profile. The API independently verifies each request.
export const PracticeRole = createContext<string | null>(null);
export function useSession() {
  const role = useContext(PracticeRole);
  return {user:role ? {role} : null};
}
