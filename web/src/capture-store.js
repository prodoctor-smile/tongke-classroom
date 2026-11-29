const name = "tongke-capture";
let connection;

function database() {
  if (!connection) {
    connection = new Promise((resolve, reject) => {
      const request = indexedDB.open(name, 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        db.createObjectStore("batches", { keyPath: "id" }).createIndex("owner", "owner");
        db.createObjectStore("chunks", { keyPath: ["batch", "sequence"] }).createIndex("batch", "batch");
      };
      request.onerror = () => reject(request.error);
      request.onsuccess = () => resolve(request.result);
    }).catch(error => { connection = undefined; throw error; });
  }
  return connection;
}

async function transaction(names, mode, action) {
  const db = await database();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(names, mode);
    const request = action(tx);
    tx.oncomplete = () => resolve(request?.result);
    tx.onabort = () => reject(tx.error ?? new Error("采集存储事务已中止。"));
  });
}

export const getBatch = id => transaction(["batches"], "readonly", tx => tx.objectStore("batches").get(id));
export const getBatches = owner => transaction(["batches"], "readonly", tx => tx.objectStore("batches").index("owner").getAll(owner));
export const getChunks = id => transaction(["chunks"], "readonly", tx => tx.objectStore("chunks").index("batch").getAll(id));
export const countChunks = id => transaction(["chunks"], "readonly", tx => tx.objectStore("chunks").index("batch").count(id));
export const putBatch = record => transaction(["batches"], "readwrite", tx => tx.objectStore("batches").put(record));
export const putChunk = (batch, chunk) => transaction(["batches", "chunks"], "readwrite", tx => {
  tx.objectStore("chunks").add(chunk);
  tx.objectStore("batches").put(batch);
});
export const removeChunk = (id, sequence) => transaction(["chunks"], "readwrite", tx => tx.objectStore("chunks").delete([id, sequence]));
export const removeBatch = id => transaction(["batches"], "readwrite", tx => tx.objectStore("batches").delete(id));

export function lockName(id) {
  return name + ":" + id;
}

export function acquireCapture(id) {
  if (!navigator.locks) return Promise.reject(new Error("此浏览器无法隔离多标签页的采集操作。"));
  let release;
  const holding = new Promise(done => { release = done; });
  return new Promise((resolve, reject) => {
    navigator.locks.request(lockName(id), { ifAvailable: true }, async lock => {
      if (!lock) throw new Error("此设备有另一个标签页正在处理本节采集。");
      resolve(release);
      await holding;
    }).catch(reject);
  });
}
