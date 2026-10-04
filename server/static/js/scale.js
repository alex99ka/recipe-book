/* Scale ingredient quantities in the reading view.
 *
 * Ingredients are free text, not structured amounts — "2 קילו אסאדו",
 * "1/2 כפית סודה", "¹/₂ כוס", "240 מ\"ל", "כף מלח". So scaling means finding the
 * numbers inside the sentence and multiplying them in place, leaving the words
 * alone.
 *
 * The maths runs in the browser because doubling is something you toggle
 * repeatedly while cooking and a round trip per tap would drag. The chosen
 * multiplier then travels with "show on screen", and scaling.py re-does the
 * same arithmetic server-side for the e-ink render — test_scale.py holds the
 * two implementations to one shared set of expectations.
 */
(function () {
  // "¹/₂" appears in text lifted from PDFs; normalise to plain digits first.
  const SUP = { '⁰':'0','¹':'1','²':'2','³':'3','⁴':'4','⁵':'5','⁶':'6','⁷':'7','⁸':'8','⁹':'9' };
  const SUB = { '₀':'0','₁':'1','₂':'2','₃':'3','₄':'4','₅':'5','₆':'6','₇':'7','₈':'8','₉':'9' };
  const VULGAR = {
    '½':'1/2','⅓':'1/3','⅔':'2/3','¼':'1/4','¾':'3/4','⅕':'1/5','⅖':'2/5',
    '⅗':'3/5','⅘':'4/5','⅙':'1/6','⅚':'5/6','⅛':'1/8','⅜':'3/8','⅝':'5/8','⅞':'7/8'
  };

  function normalise(text) {
    let out = '';
    for (const ch of text) {
      if (SUP[ch]) out += SUP[ch];
      else if (SUB[ch]) out += SUB[ch];
      else if (VULGAR[ch]) out += VULGAR[ch];
      else out += ch;
    }
    return out;
  }

  // Nearest tidy fraction, so 0.75 reads as 3/4 rather than 0.75 — and 0.33 as
  // 1/3 rather than a number nobody measures with.
  function pretty(value) {
    if (!isFinite(value)) return String(value);
    const rounded = Math.round(value * 1000) / 1000;
    if (Math.abs(rounded - Math.round(rounded)) < 0.001) return String(Math.round(rounded));

    const whole = Math.floor(rounded);
    const frac = rounded - whole;
    const options = [[1,2],[1,3],[2,3],[1,4],[3,4],[1,8],[3,8],[5,8],[7,8],[1,6],[5,6]];
    let best = null, bestErr = 0.045;   // tighter than this and 0.3 becomes "0.3"
    for (const [n, d] of options) {
      const err = Math.abs(frac - n / d);
      if (err < bestErr) { bestErr = err; best = [n, d]; }
    }
    if (best) {
      const f = best[0] + '/' + best[1];
      return whole ? whole + ' ' + f : f;
    }
    return String(Math.round(rounded * 100) / 100);
  }

  // Mixed numbers first, then fractions, then plain numbers — order matters or
  // "1 1/2" would match as "1" followed by "1/2".
  const NUM = /(\d+)\s+(\d+)\/(\d+)|(\d+)\/(\d+)|(\d+(?:[.,]\d+)?)/g;

  function scaleLine(text, factor) {
    return normalise(text).replace(NUM, function (m, w, wn, wd, n, d, plain) {
      let value;
      if (w !== undefined) value = parseInt(w, 10) + parseInt(wn, 10) / parseInt(wd, 10);
      else if (n !== undefined) value = parseInt(n, 10) / parseInt(d, 10);
      else value = parseFloat(String(plain).replace(',', '.'));
      if (!isFinite(value)) return m;
      return pretty(value * factor);
    });
  }

  function hasNumber(text) {
    NUM.lastIndex = 0;
    return NUM.test(normalise(text));
  }

  document.addEventListener('DOMContentLoaded', function () {
    const list = document.getElementById('ingList');
    if (!list) return;
    const items = [...list.querySelectorAll('li')];
    items.forEach(li => { li.dataset.original = li.textContent.trim(); });

    const badge = document.getElementById('scaleBadge');

    function apply(factor) {
      items.forEach(li => {
        const original = li.dataset.original;
        if (factor === 1) { li.textContent = original; li.classList.remove('scaled'); return; }
        if (hasNumber(original)) {
          li.textContent = scaleLine(original, factor);
        } else {
          // "כף מלח" has no number to multiply. Rather than leave it silently
          // wrong, mark it — pluralising Hebrew units correctly is a different
          // problem, and a visible ×2 is honest about what the cook must do.
          li.textContent = '×' + factor + ' ' + original;
        }
        li.classList.add('scaled');
      });
      if (badge) badge.hidden = factor === 1;

      // The cost grows with the amounts. Cost per serving does not: the
      // servings grow by the same factor, so only the count beside it changes.
      const cost = document.getElementById('costTotal');
      if (cost) cost.textContent = (Number(cost.dataset.base) * factor).toFixed(2) + ' ₪';
      const servings = document.getElementById('costServings');
      if (servings) servings.textContent = pretty(Number(servings.dataset.base) * factor);

      // The panel should show what the page shows, so the multiplier travels
      // with "show on screen" and the button says what it will do.
      const field = document.getElementById('scaleField');
      if (field) field.value = factor;
      const label = document.getElementById('showLabel');
      if (label) {
        if (!label.dataset.base) label.dataset.base = label.textContent.trim();
        label.textContent = factor === 1
          ? label.dataset.base
          : label.dataset.base + ' (×' + factor + ')';
      }
      document.querySelectorAll('.scalebtn').forEach(b => {
        b.classList.toggle('on', Number(b.dataset.factor) === factor);
      });
    }

    document.querySelectorAll('.scalebtn').forEach(btn => {
      btn.addEventListener('click', () => {
        const f = Number(btn.dataset.factor);
        document.getElementById('scaleCustom').value = f;
        apply(f);
      });
    });

    const custom = document.getElementById('scaleCustom');
    if (custom) {
      custom.addEventListener('input', () => {
        const f = Math.max(1, Math.min(50, parseInt(custom.value, 10) || 1));
        apply(f);
      });
    }
  });
})();
