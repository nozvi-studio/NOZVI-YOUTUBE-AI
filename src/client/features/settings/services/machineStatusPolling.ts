export function isMachineBusy(status: string) {
  return status === "queued" || status === "running" || status === "cancelling";
}

export function watchMachineStatus(readStatus: (signal: AbortSignal) => Promise<string | undefined>) {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout>;

  async function poll() {
    const status = await readStatus(controller.signal);
    // Retry an unavailable status, including a temporary network failure.
    if (!controller.signal.aborted && (status === undefined || isMachineBusy(status))) {
      timer = setTimeout(poll, 3000);
    }
  }

  void poll();
  return () => {
    controller.abort();
    clearTimeout(timer);
  };
}
