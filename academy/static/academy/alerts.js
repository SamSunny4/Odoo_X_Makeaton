(() => {
  const banner = document.querySelector("[data-schedule-updates]");
  if (!banner) return;
  const link = banner.querySelector("a");
  const schedule = link.href;
  let revision, busy = false;
  async function refresh() {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const res = await fetch(banner.dataset.scheduleUpdates, {cache: "no-store"});
      if (!res.ok || res.redirected) { banner.hidden = true; return; }
      const data = await res.json();
      if (revision === undefined) revision = data.revision;
      const text = data.notice || (revision !== data.revision ? "Schedule updated" : "");
      banner.hidden = !text;
      banner.classList.toggle("warning", Boolean(data.weather_date));
      link.href = data.weather_date ? schedule + "?date=" + encodeURIComponent(data.weather_date) : schedule;
      banner.querySelector("span").textContent = text;
    } catch {
      banner.hidden = true;
    } finally { busy = false; }
  }
  refresh();
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 20000);
})();
