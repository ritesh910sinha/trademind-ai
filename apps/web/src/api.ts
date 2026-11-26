export type CheckState = "ok" | "unavailable";

export interface ReadinessResponse {
  status: "ok" | "degraded";
  checks: Record<string, CheckState>;
}

/** Fetch API readiness. A 503 still carries a JSON body describing which checks failed. */
export async function fetchReadiness(signal?: AbortSignal): Promise<ReadinessResponse> {
  const response = await fetch("/api/v1/health/ready", { signal });
  if (response.status !== 200 && response.status !== 503) {
    throw new Error(`Unexpected status ${response.status}`);
  }
  return (await response.json()) as ReadinessResponse;
}
