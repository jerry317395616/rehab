// Only AES-GCM ciphertext persists. The local unlock phrase stays in memory.
const encoder = new TextEncoder();
const decode = new TextDecoder();
type Envelope = { id: string; salt: number[]; iv: number[]; cipher: ArrayBuffer; savedAt: string };
const database = () =>
  new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('rehab-encrypted-bedside-v8', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('drafts', { keyPath: 'id' });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(new Error('本设备无法打开加密草稿，请保持当前页面并恢复网络。'));
  });
async function identity(actor: string, task: string) {
  const bytes = await crypto.subtle.digest('SHA-256', encoder.encode(`${location.origin}:${actor}:${task}`));
  return Array.from(new Uint8Array(bytes), (x) => x.toString(16).padStart(2, '0')).join('');
}
async function key(phrase: string, salt: Uint8Array) {
  if (phrase.length < 10) throw new Error('草稿解锁口令至少10个字符，请妥善保管。');
  const material = await crypto.subtle.importKey('raw', encoder.encode(phrase), 'PBKDF2', false, [
    'deriveKey',
  ]);
  return crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt: salt as BufferSource, iterations: 310000, hash: 'SHA-256' },
    material,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  );
}
async function transact<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>) {
  const db = await database();
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction('drafts', mode);
      const request = run(tx.objectStore('drafts'));
      let result: T;
      request.onsuccess = () => {
        result = request.result;
      };
      tx.oncomplete = () => resolve(result);
      tx.onerror = () => reject(new Error('加密草稿保存未完成，请保持当前输入。'));
    });
  } finally {
    db.close();
  }
}
export async function saveEncrypted(actor: string, task: string, phrase: string, value: unknown) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const id = await identity(actor, task);
  const cipher = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv, additionalData: encoder.encode(id) },
    await key(phrase, salt),
    encoder.encode(JSON.stringify(value)),
  );
  await transact('readwrite', (store) =>
    store.put({ id, salt: [...salt], iv: [...iv], cipher, savedAt: new Date().toISOString() }),
  );
}
export async function readEncrypted(actor: string, task: string, phrase: string) {
  const id = await identity(actor, task);
  const envelope = await transact<Envelope | undefined>('readonly', (store) => store.get(id));
  if (!envelope) throw new Error('本设备没有此账号、本任务的加密草稿。');
  try {
    const plain = await crypto.subtle.decrypt(
      { name: 'AES-GCM', iv: new Uint8Array(envelope.iv), additionalData: encoder.encode(id) },
      await key(phrase, new Uint8Array(envelope.salt)),
      envelope.cipher,
    );
    return JSON.parse(decode.decode(plain));
  } catch {
    throw new Error('草稿解锁失败。请核对本人账号、任务及解锁口令，原密文仍保留。');
  }
}
export async function clearEncrypted(actor: string, task: string) {
  const id = await identity(actor, task);
  await transact('readwrite', (store) => store.delete(id));
}
