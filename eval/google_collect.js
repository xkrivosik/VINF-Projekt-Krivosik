// Pomocník pre ručný zber výsledkov Google do eval/google_results.txt
//
// 1. Otvor stránku výsledkov Google (odkazy sú v eval/google_urls.txt).
// 2. F12 -> Console -> vlož tento skript -> Enter.
// 3. Do schránky sa skopíruje hlavička dopytu + 10 riadkov "poradie | URL |".
//    Vlož ich pod príslušnú hlavičku v google_results.txt a pri stránkach,
//    ktoré nie sú stránkou druhu na Wikipédii/FishBase, doplň relevanciu 1/0.
(() => {
  const seen = new Set();
  const out = [];
  // organické výsledky: odkaz s nadpisom <h3> v hlavnom stĺpci (#search)
  document.querySelectorAll('#search a:has(h3)').forEach(a => {
    const url = a.href;
    if (!url.startsWith('http') || url.includes('google.') || seen.has(url)) return;
    seen.add(url);
    out.push(url);
  });
  const q = new URLSearchParams(location.search).get('q') || '';
  const lines = out.slice(0, 10).map((u, i) => `${i + 1} | ${u} |`);
  const text = `# dopyt: ${q}\n` + lines.join('\n');
  copy(text);              // copy() je funkcia DevTools konzoly
  console.log(text);
  console.log(`Skopírovaných ${lines.length} výsledkov.`);
})();
