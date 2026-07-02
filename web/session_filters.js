(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.JellyfinSessionFilters = api;
})(typeof globalThis !== "undefined" ? globalThis : window, function () {
  function clean(value) {
    return String(value ?? "").trim();
  }

  function normalized(value) {
    return clean(value).toLowerCase();
  }

  function uniqueSorted(values) {
    return Array.from(new Set(values.map(clean).filter(Boolean))).sort((a, b) =>
      a.localeCompare(b, "es", { sensitivity: "base" })
    );
  }

  function sessionMethod(session) {
    return session?.isTranscoding ? "transcoding" : "direct";
  }

  function matchesQuery(session, query) {
    const q = normalized(query);
    if (!q) return true;
    return [session.user, session.device, session.client, session.title, session.subtitle, session.detail, session.method]
      .map(normalized)
      .some((value) => value.includes(q));
  }

  function applySessionFilters(sessions, filters = {}) {
    const method = filters.method || "all";
    const user = clean(filters.user || "all");
    const device = clean(filters.device || "all");
    const query = filters.query || "";

    return (sessions || []).filter((session) => {
      if (method !== "all" && sessionMethod(session) !== method) return false;
      if (user !== "all" && clean(session.user) !== user) return false;
      if (device !== "all" && clean(session.device) !== device) return false;
      return matchesQuery(session, query);
    });
  }

  function sessionFilterOptions(sessions) {
    return {
      users: uniqueSorted((sessions || []).map((session) => session.user)),
      devices: uniqueSorted((sessions || []).map((session) => session.device)),
    };
  }

  function sessionFilterSummary(allSessions, visibleSessions) {
    const sessions = allSessions || [];
    return {
      total: sessions.length,
      visible: (visibleSessions || []).length,
      direct: sessions.filter((session) => !session.isTranscoding).length,
      transcoding: sessions.filter((session) => !!session.isTranscoding).length,
      paused: sessions.filter((session) => !!session.paused).length,
    };
  }

  return {
    applySessionFilters,
    sessionFilterOptions,
    sessionFilterSummary,
  };
});
