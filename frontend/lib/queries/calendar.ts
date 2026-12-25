import { useQuery } from "@tanstack/react-query";
import type { Race } from "@/lib/calendar/races";
import { queryKeys } from "./keys";

export function useCalendarRaces(enabled: boolean) {
  return useQuery<Race[]>({
    queryKey: queryKeys.calendarRaces(),
    queryFn: async () => {
      const response = await fetch("/calendar/races");
      if (!response.ok) throw new Error(`Race calendar unavailable (HTTP ${response.status})`);
      return response.json();
    },
    enabled,
    retry: false,
    staleTime: 3_600_000,
  });
}
