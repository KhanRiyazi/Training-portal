const HEAD = ['id', 'time', 'user_code', 'role', 'language', 'question', 'answer'];

// Run once. Then add Script property SHEET_SECRET (same value as on Render).
function setup() {
  const book = SpreadsheetApp.getActive();
  if (!book.getSheetByName('chats')) book.insertSheet('chats').appendRow(HEAD);
}

function doPost(e) {
  const reply = t => ContentService.createTextOutput(t);
  const d = JSON.parse(e.postData.contents);
  const secret = PropertiesService.getScriptProperties().getProperty('SHEET_SECRET');
  if (!secret || d.secret !== secret) return reply('denied');
  const safe = v => String(v || '').slice(0, 40000).replace(/^[=+\-@]/, "'$&"); // blocks formula injection
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    SpreadsheetApp.getActive().getSheetByName('chats').appendRow(HEAD.map(k => safe(d[k])));
  } finally {
    lock.releaseLock();
  }
  return reply('ok');
}
