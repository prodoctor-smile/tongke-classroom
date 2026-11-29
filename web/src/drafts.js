const prefix = "tongke:draft:";

export function draft(owner, ...scope) {
  const key = prefix + [owner, ...scope].join(":");
  let memory;
  return {
    key,
    load() {
      try { return JSON.parse(sessionStorage.getItem(key)) ?? memory; }
      catch { return memory; }
    },
    save(value) {
      memory = value;
      try { sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* memory still holds the form */ }
    },
    clear() {
      memory = undefined;
      try { sessionStorage.removeItem(key); } catch { /* storage is unavailable */ }
    },
  };
}

export function clearDrafts(owner) {
  try {
    for (let index = sessionStorage.length - 1; index >= 0; index--) {
      const key = sessionStorage.key(index);
      if (key?.startsWith(prefix) && (!owner || key.startsWith(prefix + owner + ":"))) {
        sessionStorage.removeItem(key);
      }
    }
  } catch { /* storage is unavailable */ }
}
