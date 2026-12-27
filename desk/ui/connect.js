// One mounted component in CWF. Keep chart and conversation state when switching tabs.
let requestVersion = 0;
return async function show(area, symbol, trends) {
  const version = ++requestVersion;
  if (pending) throw Error("Attendez la fin de la demande en cours.");
  if (!loaded || activeDesk !== area || !trends) {
    await loadDesk(area);
    if (version !== requestVersion || host.hidden) return;
    loaded = true;
  }
  if (trends) await openTrends(symbol);
};
