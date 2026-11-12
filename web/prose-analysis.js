/* Prose analysis: the numbers behind the manuscript Insights.

   Pure and DOM-free. `plainText` turns a chapter's Markdown into the words
   an author actually wrote (links become their visible label, embeds their
   caption, layout comments vanish); `analyze` measures one chapter and
   `merge` adds chapters into a book or a series, so every total is a sum
   and every average is recomputed from sums, never averaged.

   Word tokens follow manuscript-text.js and world/manuscript/metrics.py
   exactly: the three must agree on a chapter's word count. Sentence,
   dialogue and dialogue-tag rules are documented beside their code; the
   fixtures under tests/fixtures/prose/ pin them. */
(function attachAtlasProseAnalysis(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasProseAnalysis = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function proseAnalysisModule() {
  'use strict';

  // -------------------------------------------------------------------
  // Tokens
  // -------------------------------------------------------------------

  const WORD_RE = /[\p{L}\p{M}\p{N}]+(?:['’-][\p{L}\p{M}\p{N}]+)*/gu;
  const WORD_CHAR_RE = /[\p{L}\p{M}\p{N}]/gu;
  const ATLAS_COMMENT_RE = /<!--\s*\/?atlas:[^>]*-->/g;
  const EMBED_RE = /!\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]/g;
  const WIKILINK_RE = /\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]/g;
  const MD_LINK_RE = /\[([^\]\n]*)\]\([^)\n]*\)/g;
  const OPTION_RE = /^(?:width=(?:25|50|75|100)|align=(?:left|center|right))$/;
  /* Pending suggestions (manuscript-suggest.js) count on neither side: the
     words struck for removal are left out and proposed words are counted
     apart, as "suggested" (world/manuscript/suggestions.py mirrors). */
  const SUGGESTION_RE = /<!-- atlas:(ins|del) id=[A-Za-z0-9_-]{1,40}(?: by="[^"<>\n]{0,60}")?(?: at=[0-9TZ:.-]{1,24})? -->([\s\S]*?)<!-- \/atlas:\1 -->/g;
  const settled = markdown => (markdown.includes('<!-- atlas:') ? markdown.replace(SUGGESTION_RE, '') : markdown);

  /* The caption of `![[sheet.png|The sea routes|width=50|align=right]]`:
     the alias minus its trailing layout options (manuscript-design.js). */
  function embedCaption(alias) {
    const parts = String(alias || '').split('|');
    while (parts.length && OPTION_RE.test(parts[parts.length - 1].trim())) parts.pop();
    return parts.join('|').trim();
  }

  function wikilinkLabel(target, alias) {
    if (alias && alias.trim()) return alias.trim();
    const clean = String(target || '').split('#')[0].trim();
    const slash = clean.lastIndexOf('/');
    return slash >= 0 ? clean.slice(slash + 1) : clean;
  }

  /* Markdown → the author's words, one string per block. Headings stay
     (they are words the author wrote) but are marked so sentence and
     dialogue statistics can leave them out. */
  function plainBlocks(markdown) {
    const text = settled(String(markdown || ''))
      .replace(/\r\n?/g, '\n')
      .replace(ATLAS_COMMENT_RE, '')
      .replace(EMBED_RE, (_, path, alias) => embedCaption(alias))
      .replace(WIKILINK_RE, (_, target, alias) => wikilinkLabel(target, alias))
      .replace(MD_LINK_RE, '$1');
    const blocks = [];
    for (const raw of text.split(/\n[ \t]*\n+/)) {
      const lines = raw.split('\n').map(line => line.replace(/\s+$/, '')).filter(line => line.trim());
      if (!lines.length) continue;
      let kind = 'paragraph';
      const cleaned = [];
      for (let line of lines) {
        if (/^\s*(?:-{3,}|\*{3,}|_{3,}|\*\s\*\s\*)\s*$/.test(line)) continue;
        const heading = /^\s*(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
        if (heading) { kind = 'heading'; line = heading[2]; }
        else {
          line = line.replace(/^\s*>\s?/, '');
          const list = /^\s*(?:[-*+]|\d+[.)])\s+/.exec(line);
          if (list) { if (kind === 'paragraph') kind = 'list'; line = line.slice(list[0].length); }
        }
        if (line.trim()) cleaned.push(line.trim());
      }
      if (!cleaned.length) continue;
      // Emphasis markers split a drop cap (`**H**umanity`) into two tokens
      // unless they go first; the counters and the engine both see prose.
      blocks.push({ kind, text: stripInlineMarkup(cleaned.join(' ')) });
    }
    return blocks;
  }

  function plainText(markdown) {
    return plainBlocks(markdown).map(block => block.text).join('\n\n');
  }

  /* Emphasis and code markers carry no words, so they only matter for the
     sentence text shown to the author. */
  function stripInlineMarkup(text) {
    return String(text || '')
      .replace(/(\*\*|__)(?=\S)([\s\S]*?\S)\1/g, '$2')
      .replace(/(\*|_)(?=\S)([^*_\n]*?\S)\1/g, '$2')
      .replace(/`([^`\n]*)`/g, '$1');
  }

  function wordCount(markdown) {
    return (plainText(markdown).match(WORD_RE) || []).length;
  }

  /* Words in a chapter's pending insertions, by the same rules. */
  function suggestedWordCount(markdown) {
    const text = String(markdown || '');
    if (!text.includes('<!-- atlas:ins')) return 0;
    const proposed = Array.from(text.matchAll(SUGGESTION_RE)).filter(match => match[1] === 'ins')
      .map(match => match[2]).join('\n\n');
    return wordCount(proposed);
  }

  function wordChars(word) {
    return (String(word).match(WORD_CHAR_RE) || []).length;
  }

  // -------------------------------------------------------------------
  // Sentences
  // -------------------------------------------------------------------

  const ABBREVIATIONS = new Set([
    'mr', 'mrs', 'ms', 'dr', 'st', 'jr', 'sr', 'vs', 'etc', 'e.g', 'i.e', 'prof',
    'gen', 'capt', 'lt', 'sgt', 'col', 'cmdr', 'adm', 'maj', 'mt', 'no', 'fig',
    'ch', 'vol', 'pp', 'approx', 'dept', 'est', 'inc', 'ltd', 'co', 'rev', 'hon', 'p.m', 'a.m',
  ]);
  const SENTENCE_STARTERS = new Set(['He', 'She', 'They', 'It', 'We', 'You', 'The', 'A', 'An', 'But', 'And', 'Then', 'There', 'This', 'That', 'When', 'Now', 'Her', 'His']);
  const TERMINATORS = new Set(['.', '!', '?', '…']);
  const CLOSERS = /["”’')\]»]/;
  const OPENERS = /["“‘'(\[«]/;

  function isUpper(ch) {
    return ch && ch !== ch.toLowerCase() && ch === ch.toUpperCase();
  }

  function isDigit(ch) {
    return ch >= '0' && ch <= '9';
  }

  /* Where sentences end inside one paragraph: after `.`, `!`, `?` or an
     ellipsis, plus any closing quotes or brackets, when what follows is the
     start of something new (a capital, a digit, an opening quote) and the
     word before is not an abbreviation or initial. A terminator inside a
     quotation that a tag continues (`"Go!" she said.`) does not end the
     sentence, because `she` is lowercase. The paragraph end always does. */
  function sentenceSpans(text) {
    const spans = [];
    const n = text.length;
    let start = 0;
    let i = 0;
    while (i < n) {
      const ch = text[i];
      let terminal = false;
      if (TERMINATORS.has(ch)) {
        let j = i;
        while (j < n && (TERMINATORS.has(text[j]) || text[j] === ')' || CLOSERS.test(text[j]))) j += 1;
        const isEllipsis = ch === '…' || (ch === '.' && text[i + 1] === '.');
        const closers = text.slice(i, j);
        if (j >= n) {
          terminal = true;
        } else if (/\s/.test(text[j])) {
          let k = j;
          while (k < n && /\s/.test(text[k])) k += 1;
          const next = text[k];
          const opensNext = next !== undefined && (isUpper(next) || isDigit(next) || OPENERS.test(next));
          // `"Fine!" Tom shouted.` is one sentence: the quote closed and a
          // tag follows, even though `Tom` is capitalised.
          const quoteClosed = /["”’']/.test(closers);
          const tagFollows = quoteClosed && !OPENERS.test(next) && Boolean(tagInWords(text.slice(k).split(/\s+/).filter(Boolean).slice(0, 6), 'after', true));
          if (opensNext && !tagFollows) {
            const before = /([\p{L}\p{N}.]+)$/u.exec(text.slice(start, i));
            const token = before ? before[1].toLowerCase().replace(/\.+$/, '') : '';
            const initial = token.length === 1 && /\p{L}/u.test(token) && ch === '.' && !isEllipsis;
            // `Mr. Vale` is one sentence; `… the sea." She` is two; `at 3 p.m.
            // He left.` ends where a plain sentence starter follows.
            const nextWord = (/^[\p{L}]+/u.exec(text.slice(k)) || [''])[0];
            const abbreviation = ABBREVIATIONS.has(token) && ch === '.' && !isEllipsis && closers.length === 1
              && !SENTENCE_STARTERS.has(nextWord);
            terminal = !(initial || abbreviation);
          }
        }
        if (terminal) {
          spans.push({ from: start, to: j });
          start = j;
          while (start < n && /\s/.test(text[start])) start += 1;
          i = Math.max(j, start);
          continue;
        }
        i = j;
        continue;
      }
      i += 1;
    }
    if (start < n && text.slice(start).trim()) spans.push({ from: start, to: n });
    return spans;
  }

  const TIERS = Object.freeze([
    { label: '<5 (1–4)', min: 1, max: 4 },
    { label: '5–9', min: 5, max: 9 },
    { label: '10–19', min: 10, max: 19 },
    { label: '20–29', min: 20, max: 29 },
    { label: '30–39', min: 30, max: 39 },
    { label: '40+', min: 40, max: Infinity },
  ]);

  function tierIndex(words) {
    for (let i = 0; i < TIERS.length; i += 1) if (words <= TIERS[i].max) return i;
    return TIERS.length - 1;
  }

  // -------------------------------------------------------------------
  // Dialogue
  // -------------------------------------------------------------------

  /* Quoted speech inside one paragraph. Double quotes by default (straight
     or curly); single quotes for the British convention, where an
     apostrophe inside a word never opens or closes. `carry` says the
     previous paragraph ended with speech still open, so a paragraph that
     begins with an opening quote continues it rather than toggling. */
  function dialogueSpans(text, carry, style) {
    const single = style === 'single';
    const spans = [];
    let open = -1;
    const n = text.length;
    let i = 0;
    if (carry && n && (single ? /[‘']/ : /["“]/).test(text[0])) {
      open = 0;
      i = 1;
    }
    for (; i < n; i += 1) {
      const ch = text[i];
      const prev = i > 0 ? text[i - 1] : '';
      const next = i + 1 < n ? text[i + 1] : '';
      if (single) {
        if (ch === '‘') { if (open < 0) open = i; continue; }
        if (ch === '’') {
          if (open >= 0 && !(/[\p{L}\p{N}]/u.test(prev) && /[\p{L}\p{N}]/u.test(next))) { spans.push({ from: open, to: i + 1 }); open = -1; }
          continue;
        }
        if (ch === "'") {
          const afterBoundary = !prev || /[\s(\[—–-]/.test(prev);
          const beforeBoundary = !next || /[\s.,;:!?)\]—–-]/.test(next);
          if (open < 0 && afterBoundary && /[\p{L}\p{N}“"]/u.test(next)) open = i;
          else if (open >= 0 && beforeBoundary && !afterBoundary) { spans.push({ from: open, to: i + 1 }); open = -1; }
        }
        continue;
      }
      if (ch === '“') { if (open < 0) open = i; continue; }
      if (ch === '”') { if (open >= 0) { spans.push({ from: open, to: i + 1 }); open = -1; } continue; }
      if (ch === '"') {
        if (open < 0) open = i;
        else { spans.push({ from: open, to: i + 1 }); open = -1; }
      }
    }
    let carryOut = false;
    if (open >= 0) { spans.push({ from: open, to: n }); carryOut = true; }
    return { spans, carry: carryOut };
  }

  // -------------------------------------------------------------------
  // Dialogue tags
  // -------------------------------------------------------------------

  const IRREGULAR_PAST = {
    say: 'said', tell: 'told', begin: 'began', go: 'went', swear: 'swore', sing: 'sang',
    read: 'read', weep: 'wept', speak: 'spoke', cry: 'cried', lie: 'lied', bid: 'bade',
    breathe: 'breathed', think: 'thought', shout: 'shouted', put: 'put', let: 'let', cut: 'cut',
    grind: 'ground', bite: 'bit', spit: 'spat', ring: 'rang', bring: 'brought', teach: 'taught',
    forbid: 'forbade', win: 'won', hiss: 'hissed', break: 'broke', burst: 'burst', wind: 'wound',
  };
  const SPEECH_VERBS = [
    'say', 'ask', 'tell', 'speak', 'reply', 'answer', 'whisper', 'shout', 'snap', 'hiss', 'bark',
    'breathe', 'sigh', 'shriek', 'croak', 'mutter', 'boom', 'call', 'roar', 'spit', 'scream',
    'offer', 'chuckle', 'add', 'echo', 'scoff', 'laugh', 'growl', 'finish', 'grunt', 'chirp',
    'mumble', 'continue', 'admit', 'respond', 'cry', 'murmur', 'repeat', 'suggest', 'interrupt',
    'agree', 'gasp', 'urge', 'thunder', 'beg', 'stammer', 'coo', 'order', 'rasp', 'stutter',
    'exclaim', 'demand', 'insist', 'wonder', 'muse', 'remark', 'note', 'observe', 'declare',
    'announce', 'state', 'explain', 'argue', 'protest', 'plead', 'prompt', 'press', 'warn',
    'caution', 'joke', 'tease', 'taunt', 'sneer', 'jeer', 'mock', 'purr', 'drawl', 'grumble',
    'groan', 'moan', 'wail', 'sob', 'weep', 'yell', 'bellow', 'holler', 'howl', 'bawl', 'squeak',
    'squeal', 'yelp', 'blurt', 'babble', 'ramble', 'chatter', 'prattle', 'lie', 'confess',
    'concede', 'counter', 'retort', 'rejoin', 'quip', 'snort', 'huff', 'pant', 'wheeze', 'choke',
    'gulp', 'hesitate', 'venture', 'propose', 'promise', 'vow', 'swear', 'curse', 'pray', 'intone',
    'chant', 'sing', 'hum', 'recite', 'read', 'quote', 'correct', 'clarify', 'elaborate',
    'conclude', 'begin', 'start', 'resume', 'inquire', 'enquire', 'query', 'question', 'probe',
    'request', 'command', 'instruct', 'direct', 'advise', 'recommend', 'remind', 'reassure',
    'soothe', 'comfort', 'console', 'apologise', 'apologize', 'thank', 'greet', 'welcome', 'hail',
    'address', 'inform', 'report', 'relate', 'recount', 'narrate', 'describe', 'whimper', 'whine',
    'snivel', 'sniff', 'giggle', 'titter', 'cackle', 'guffaw', 'crow', 'gloat', 'brag', 'boast',
    'marvel', 'exhale', 'splutter', 'sputter', 'cough', 'snarl', 'seethe', 'fume', 'rage',
    'grate', 'hush', 'shush', 'bid', 'assure', 'affirm', 'assert', 'contend', 'maintain',
    'acknowledge', 'accuse', 'challenge', 'object', 'reason', 'speculate', 'guess', 'venture',
    'offer', 'volunteer', 'interject', 'interpose', 'chime', 'pipe', 'put in', 'go on', 'call out',
    'point out', 'cut in', 'break in', 'burst out', 'trail off', 'wind up', 'bite out', 'grind out',
    'think', 'shout', 'lisp', 'slur', 'trill', 'sob', 'simper', 'smirk', 'grin', 'beam', 'frown',
    'nod', 'shrug', 'wince', 'grimace',
  ];

  /* Every inflection of a base verb, so `she said` and `says she` and
     `saying` all count for the same tag family. */
  function inflections(base) {
    const forms = new Set([base]);
    const head = base.split(' ')[0];
    const tail = base.includes(' ') ? base.slice(head.length) : '';
    // A phrase such as `go on` inflects on its head: went on, going on.
    const past = IRREGULAR_PAST[head];
    function add(form) { forms.add(form + tail); }
    if (past) add(past);
    if (/[^aeiou]y$/.test(head)) { add(head.slice(0, -1) + 'ied'); add(head.slice(0, -1) + 'ies'); add(head + 'ing'); }
    else if (head.endsWith('e')) { add(head + 'd'); add(head + 's'); add(head.slice(0, -1) + 'ing'); }
    else if (/(?:[^aeiou][aeiou][bdgmnprt])$/.test(head) && !/(?:er|en|it|on|el|ow)$/.test(head)) {
      const last = head[head.length - 1];
      add(head + last + 'ed'); add(head + last + 'ing'); add(head + (/(?:s|x|z|ch|sh)$/.test(head) ? 'es' : 's'));
    } else { add(head + 'ed'); add(head + 'ing'); add(head + (/(?:s|x|z|ch|sh)$/.test(head) ? 'es' : 's')); }
    return forms;
  }

  const TAG_FORMS = new Map();
  for (const base of SPEECH_VERBS) for (const form of inflections(base)) if (!TAG_FORMS.has(form)) TAG_FORMS.set(form, base);
  // Irregular pasts only count for speech verbs: `went` and `put` are beats, not tags.

  const PRONOUNS = new Set(['he', 'she', 'they', 'i', 'we', 'you', 'it', 'one', 'someone', 'somebody', 'everyone']);
  const DETERMINERS = new Set(['the', 'a', 'an', 'his', 'her', 'their', 'its', 'my', 'our', 'your', 'this', 'that', 'each', 'one', 'another', 'some', 'every', 'both']);

  /* A subject that can carry a speech verb: a pronoun, one or two
     capitalised names, or a determiner plus one or two nouns. Returns the
     number of words consumed, or 0. */
  function subjectLength(words, start, direction) {
    const at = index => (words[index] || '').replace(/[^\p{L}\p{N}'’-]/gu, '');
    const first = at(start);
    if (!first) return 0;
    if (PRONOUNS.has(first.toLowerCase())) return 1;
    if (isUpper(first[0])) {
      const second = at(start + direction);
      return second && isUpper(second[0]) && !TAG_FORMS.has(second.toLowerCase()) ? 2 : 1;
    }
    if (direction > 0 && DETERMINERS.has(first.toLowerCase())) {
      const second = at(start + 1);
      if (!second || TAG_FORMS.has(second.toLowerCase())) return 0;
      const third = at(start + 2);
      return third && !TAG_FORMS.has(third.toLowerCase()) && /^[\p{L}]+$/u.test(third) && !ADVERB_RE.test(third) ? 3 : 2;
    }
    if (direction < 0) {
      // Walking backwards from the verb: "the old man said," reads man ← old ← the.
      let length = 0;
      for (let k = 0; k < 3; k += 1) {
        const word = at(start - k);
        if (!word) break;
        length += 1;
        if (DETERMINERS.has(word.toLowerCase())) return length;
      }
      return 0;
    }
    return 0;
  }

  const ADVERB_RE = /^[\p{L}]{3,}ly$/u;
  const NOT_ADVERBS = new Set([
    'only', 'family', 'early', 'likely', 'holy', 'ally', 'rely', 'apply', 'supply', 'reply',
    'july', 'belly', 'jelly', 'bully', 'silly', 'lily', 'folly', 'rally', 'tally', 'sally',
    'ugly', 'lonely', 'lovely', 'friendly', 'elderly', 'orderly', 'deadly', 'lively', 'wobbly',
    'italy', 'fly', 'butterfly', 'assembly', 'anomaly', 'monopoly', 'melancholy', 'homily',
    'bodily', 'burly', 'curly', 'daily', 'dolly', 'holly', 'jolly', 'molly', 'polly', 'willy',
    'nelly', 'sully', 'wily', 'oily', 'surly', 'unruly', 'unlikely', 'unholy', 'ghastly', 'ghostly',
    'godly', 'goodly', 'kingly', 'knightly', 'manly', 'womanly', 'saintly', 'scholarly', 'timely',
    'costly', 'comely', 'homely', 'measly', 'portly', 'princely', 'queenly', 'shapely', 'sickly',
    'sprightly', 'stately', 'worldly', 'cowardly', 'motherly', 'fatherly', 'brotherly', 'sisterly',
    'heavenly', 'earthly', 'beastly', 'weekly', 'monthly', 'yearly', 'nightly', 'hourly',
  ]);

  /* Other book languages mark their adverbs with their own endings:
     French -ment (rapidement, but not moment), Spanish and Portuguese
     -mente, German the few suffixes that only ever make adverbs
     (glücklicherweise, einigermaßen, rückwärts). Polish adverbs end in the
     -o and -e its adjectives and nouns end in too, so a Polish book has no
     pattern and the Adverbs lens and count are not offered for it. */
  const OTHER_ADVERBS = Object.freeze({
    fr: { re: /^[\p{L}]{2,}(?:[eéiuû]|am|em)ment$/u, not: new Set([
      'moment', 'comment', 'sentiment', 'gouvernement', 'mouvement', 'monument', 'élément', 'argument',
      'testament', 'tempérament', 'jugement', 'logement', 'changement', 'commencement', 'événement',
      'évènement', 'enseignement', 'département', 'appartement', 'parlement', 'régiment', 'règlement',
      'bâtiment', 'vêtement', 'aliment', 'ciment', 'compliment', 'détriment', 'firmament', 'instrument',
      'document', 'supplément', 'traitement', 'sacrement', 'serment', 'tourment', 'segment', 'fragment',
      'agrément', 'armement', 'campement', 'châtiment', 'dénouement', 'dévouement', 'engagement',
      'équipement', 'établissement', 'jument', 'piment', 'rudiment', 'ornement',
      'roulement', 'sifflement', 'craquement', 'grondement', 'hurlement', 'frémissement', 'gémissement',
      'battement', 'rugissement', 'murmurement', 'tremblement', 'claquement', 'grincement', 'aboiement',
      'froissement', 'bourdonnement', 'jaillissement', 'rassemblement', 'soulèvement', 'mécontentement',
      'étonnement', 'émerveillement', 'isolement', 'moments', 'clément', 'véhément', 'dément',
    ]) },
    es: { re: /^[\p{L}]{3,}mente$/u, not: new Set(['mente', 'demente', 'clemente', 'simiente', 'vehemente']) },
    pt: { re: /^[\p{L}]{3,}mente$/u, not: new Set(['mente', 'demente', 'clemente', 'semente', 'veemente']) },
    de: { re: /^[\p{L}]{3,}(?:weise|maßen|massen|wärts)$/u, not: new Set(['waise', 'ameise']) },
  });
  // The book languages the Adverbs lens reads.
  const ADVERB_LANGUAGES = Object.freeze(['en', ...Object.keys(OTHER_ADVERBS)]);

  function adverbLanguage(language) {
    const code = String(language || 'en').split('-')[0].toLowerCase();
    return ADVERB_LANGUAGES.includes(code) ? code : '';
  }

  /* Whether a word is an adverb in a book written in `language` (en by
     default); never, in a language without a pattern. */
  function isAdverb(word, language = 'en') {
    const lower = word.toLowerCase();
    if (language === 'en' || !language) return ADVERB_RE.test(lower) && !NOT_ADVERBS.has(lower);
    const other = OTHER_ADVERBS[adverbLanguage(language)];
    return Boolean(other) && other.re.test(lower) && !other.not.has(lower);
  }

  // -------------------------------------------------------------------
  // Syllables, for the readability scores
  // -------------------------------------------------------------------

  /* An estimate, and openly so: counting syllables exactly needs a
     pronunciation dictionary, which is megabytes for a number that moves a
     Flesch score by a point or two. This is the standard vowel-group count
     with the corrections that matter most in prose -- a silent final `e`,
     `-le` after a consonant, and the common endings that do or do not add a
     beat. Names and invented words are where it is least reliable, which is
     also where no dictionary would help. `readability.estimated` says so on
     every surface that shows a score. */
  const VOWELS = 'aeiouy';
  const SILENT_ES = /(?:[^aeiouy]|^)[^aeiouy]*e$/;
  const ADDS_A_BEAT = /(?:[^aeiouy]le|[aeiouy]{2}l|ia|io|ua|uo|eo|ea[rl]|ism|ist)$/;

  function syllables(word) {
    const lower = String(word || '').toLowerCase().replace(/[^a-z]/g, '');
    if (!lower) return 0;
    if (lower.length <= 3) return 1;
    let groups = 0;
    let inVowel = false;
    for (const ch of lower) {
      const vowel = VOWELS.includes(ch);
      if (vowel && !inVowel) groups += 1;
      inVowel = vowel;
    }
    // A final `e` is usually silent (`stone`, `wrote`) unless it is the only
    // vowel group or the word ends `-le` after a consonant (`castle`).
    if (lower.endsWith('e') && !lower.endsWith('le') && groups > 1
        && SILENT_ES.test(lower)) groups -= 1;
    // `-ed` is a beat only after t or d: `wanted`, `landed`, not `walked`.
    if (/[^td]ed$/.test(lower) && groups > 1) groups -= 1;
    if (ADDS_A_BEAT.test(lower)) groups += 1;
    return Math.max(1, groups);
  }

  // -------------------------------------------------------------------
  // Passive voice
  // -------------------------------------------------------------------

  /* A form of `be` (or `get`) followed by a past participle, allowing
     adverbs and `not` in between: "was taken", "had been quietly moved",
     "got broken". Without a part-of-speech tagger this is the detection
     every style checker uses, and its whole difficulty is telling a
     participle from an adjective -- "was tired" reads passive to a matcher
     and is not. PARTICIPLE_ADJECTIVES holds the ones common enough in prose
     to be worth excluding; tests/test_prose_passive.py measures what the
     rule gets right on hand-labelled sentences and pins the number. */
  const BE_FORMS = new Set(['is', 'are', 'was', 'were', 'be', 'been', 'being',
    'am', "isn't", "aren't", "wasn't", "weren't", 'get', 'gets', 'got',
    'gotten', 'become', 'becomes', 'became']);
  const PASSIVE_SKIP = new Set(['not', 'never', 'also', 'still', 'already',
    'always', 'now', 'then', 'just', 'ever', 'soon', 'once', 'again',
    'often', 'seldom', 'rarely', 'soon', 'soundly', 'being', 'been']);

  //: Irregular past participles: no -ed to spot them by.
  const PARTICIPLES = new Set([
    'been', 'borne', 'born', 'beaten', 'become', 'begun', 'bent', 'bound',
    'bitten', 'bled', 'blown', 'broken', 'brought', 'built', 'burnt', 'burst',
    'bought', 'caught', 'chosen', 'clung', 'come', 'cost', 'cut', 'dealt',
    'dug', 'done', 'drawn', 'driven', 'drunk', 'eaten', 'fallen', 'fed',
    'felt', 'fought', 'found', 'flown', 'forbidden', 'forgotten', 'forgiven',
    'frozen', 'given', 'gone', 'ground', 'grown', 'hung', 'heard', 'hidden',
    'hit', 'held', 'hurt', 'kept', 'known', 'laid', 'led', 'left', 'lent',
    'let', 'lit', 'lost', 'made', 'meant', 'met', 'paid', 'put', 'read',
    'ridden', 'rung', 'risen', 'run', 'said', 'seen', 'sold', 'sent', 'set',
    'shaken', 'shed', 'shone', 'shot', 'shown', 'shut', 'sung', 'sunk', 'sat',
    'slain', 'slept', 'slid', 'sown', 'spoken', 'sped', 'spent', 'spilt',
    'spun', 'split', 'spread', 'sprung', 'stood', 'stolen', 'stuck', 'stung',
    'struck', 'sworn', 'swept', 'swollen', 'swum', 'swung', 'taken', 'taught',
    'torn', 'told', 'thought', 'thrown', 'thrust', 'trodden', 'understood',
    'woken', 'worn', 'woven', 'wept', 'won', 'wound', 'written', 'wrought',
  ]);

  /* Words that look like participles but are ordinary adjectives after `be`.
     "She was tired" is not passive; "the rope was frayed by the rock" is,
     and an agent phrase (`by …`) overrules this list. */
  const PARTICIPLE_ADJECTIVES = new Set([
    'tired', 'interested', 'excited', 'bored', 'worried', 'pleased',
    'surprised', 'frightened', 'scared', 'confused', 'concerned', 'amused',
    'annoyed', 'ashamed', 'astonished', 'delighted', 'determined',
    'disappointed', 'embarrassed', 'exhausted', 'satisfied', 'shocked',
    'supposed', 'used', 'accustomed', 'crowded', 'drunk', 'gone', 'done',
    'finished', 'married', 'prepared', 'qualified', 'related', 'seated',
    'situated', 'aged', 'armed', 'closed', 'open', 'known', 'unknown',
    'dressed', 'lost', 'wounded', 'injured', 'blessed', 'cursed',
  ]);

  function looksLikeParticiple(word) {
    const lower = String(word || '').toLowerCase();
    if (PARTICIPLES.has(lower)) return true;
    if (lower.length < 4) return false;
    // Regular participles. `-ied` covers carried, buried; `-ed` the rest.
    return /(?:[^aeiou]ed|ied|eed|ked|ped|ted|ded|ned|led|red|sed|ved|zed|ged|xed|wed|med|bed|fed|ched|shed|ssed)$/.test(lower)
      || /ed$/.test(lower);
  }

  /* The passive constructions in one sentence, as text spans. */
  function passiveSpans(words, from, to, text) {
    const inside = [];
    for (let i = 0; i < words.length; i += 1) {
      if (words[i].from >= from && words[i].from < to) inside.push(i);
    }
    const found = [];
    for (let n = 0; n < inside.length; n += 1) {
      const at = inside[n];
      const be = words[at].text.toLowerCase();
      if (!BE_FORMS.has(be)) continue;
      // Walk past adverbs and negations to the next content word.
      let step = n + 1;
      let hops = 0;
      while (step < inside.length && hops < 3) {
        const word = words[inside[step]].text.toLowerCase();
        if (PASSIVE_SKIP.has(word) || isAdverb(word)) { step += 1; hops += 1; continue; }
        break;
      }
      if (step >= inside.length) continue;
      const partAt = inside[step];
      const participle = words[partAt].text.toLowerCase();
      if (!looksLikeParticiple(participle)) continue;
      // An agent phrase settles it even for a word on the adjective list:
      // "was tired" is a state, "was tired out by the climb" is not.
      const after = text.slice(words[partAt].to, Math.min(to, words[partAt].to + 24)).toLowerCase();
      const agent = /^\s*by\s+\p{L}/u.test(after);
      if (!agent && PARTICIPLE_ADJECTIVES.has(participle)) continue;
      // `be` + participle of `be` is not itself the passive: "had been" needs
      // the word after it, which the walk above already reaches.
      if (participle === 'been' || participle === 'being') continue;
      found.push({ from: words[at].from, to: words[partAt].to,
                   be, participle, agent });
      n = step;
    }
    return found;
  }

  /* The tag bound to one quotation. After the closing quote: `," she said`,
     `?" asked the guard`, `!" Tom said softly`. Before the opening quote:
     `Tom said, "…"`, `said Tom, "…"`. A beat (`She turned. "…"`) has no
     speech verb next to the quote and is not a tag. */
  function tagFor(text, span, prevEnd, nextStart, prevTaggedAfter = false) {
    const inner = text.slice(span.from + 1, span.to - 1).replace(/["”’'\s]+$/, '');
    const last = inner[inner.length - 1] || '';
    const after = text.slice(span.to, nextStart);
    const afterWords = after.trim().split(/\s+/).filter(Boolean).slice(0, 6);
    const spaceFirst = /^\s/.test(after);
    const found = tagInWords(afterWords, 'after', /[,!?…—–-]/.test(last) || (afterWords[0] && !isUpper(afterWords[0][0])));
    if (found) return { ...found, side: 'after', spaceFirst };
    const before = text.slice(prevEnd, span.from);
    // `…the old man replied. Tom said, "…"`: only the last clause carries the tag.
    const clause = before.trim().split(/(?<=[.!?…])\s+/).pop() || '';
    const beforeWords = clause.split(/\s+/).filter(Boolean).slice(-6);
    const trailing = before.trim().slice(-1);
    // `"Go now," Mara whispered, "before the tide turns."`: the tag already
    // belongs to the first quotation.
    const sameClause = !/[.!?…]/.test(before);
    if (/[,:]/.test(trailing) && !(prevTaggedAfter && sameClause)) {
      const back = tagInWords(beforeWords, 'before', true);
      if (back) return { ...back, side: 'before' };
    }
    return null;
  }

  function clean(word) {
    return String(word || '').replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}'’]+$/gu, '');
  }

  /* The speech verb starting at one word: a two-word phrase (`went on`,
     `put in`) wins over the bare word so `he went on` is a tag while
     `he went` alone stays a beat. */
  function verbFrom(lower, at) {
    const pair = lower[at + 1] ? lower[at] + ' ' + lower[at + 1] : '';
    if (pair && TAG_FORMS.has(pair)) return { form: pair, base: TAG_FORMS.get(pair), length: 2 };
    if (TAG_FORMS.has(lower[at])) return { form: lower[at], base: TAG_FORMS.get(lower[at]), length: 1 };
    return null;
  }

  function tagInWords(words, side, allowed) {
    if (!words.length || !allowed) return null;
    const lower = words.map(word => clean(word).toLowerCase());
    // The subject is kept as written, so a named speaker can be told apart
    // from `she` or `the guard`.
    const tag = (hit, adverb, from = 0, to = 0) => ({ form: hit.form, base: hit.base, adverb,
      subject: words.slice(from, to).map(clean).filter(Boolean).join(' ') });
    // subject then verb: `she said`, `Tom said`, `the old man said` (verb at index 3)
    for (let s = 0; s < Math.min(4, words.length); s += 1) {
      const verbAt = s;
      const hit = verbFrom(lower, verbAt);
      if (hit) {
        if (verbAt === 0 && side === 'after') {
          // verb first: said Tom / asked the guard
          const length = subjectLength(words, hit.length, 1);
          if (length) return tag(hit, adverbNear(words, verbAt, hit.length + length), hit.length, hit.length + length);
          continue;
        }
        const subject = subjectLength(words, verbAt - 1, -1);
        if (subject && verbAt - subject >= 0 && (verbAt - subject === 0 || side === 'before')) {
          return tag(hit, adverbNear(words, verbAt, verbAt + hit.length), verbAt - subject, verbAt);
        }
      } else if (verbAt >= 1 && isAdverb(lower[verbAt]) && verbFrom(lower, verbAt + 1)) {
        // she softly said
        const subject = subjectLength(words, verbAt - 1, -1);
        if (subject && verbAt - subject === 0) return tag(verbFrom(lower, verbAt + 1), lower[verbAt], 0, verbAt);
      }
    }
    if (side === 'before') {
      const pair = lower.length >= 2 ? verbFrom(lower, lower.length - 2) : null;
      const last = pair && pair.length === 2
        ? { hit: pair, at: lower.length - 2 }
        : { hit: verbFrom(lower, lower.length - 1), at: lower.length - 1 };
      if (last.hit) {
        const subject = subjectLength(words, last.at - 1, -1);
        if (subject) return tag(last.hit, null, last.at - subject, last.at);
      }
      // said Tom, "…"
      for (let v = 0; v < lower.length - 1; v += 1) {
        const hit = verbFrom(lower, v);
        const length = hit ? subjectLength(words, v + hit.length, 1) : 0;
        if (length) return tag(hit, null, v + hit.length, v + hit.length + length);
      }
    }
    return null;
  }

  function adverbNear(words, verbAt, afterIndex) {
    const after = clean(words[afterIndex] || '');
    if (after && isAdverb(after)) return after.toLowerCase();
    const before = clean(words[verbAt - 1] || '');
    if (before && isAdverb(before)) return before.toLowerCase();
    return null;
  }

  /* An unknown `-ed` word in the verb slot right after a comma-closed
     quote is worth showing the author as a possible tag. */
  function candidateFor(text, span, prevEnd, nextStart) {
    const inner = text.slice(span.from + 1, span.to - 1).replace(/["”’'\s]+$/, '');
    if (/[,]$/.test(inner)) {
      const words = text.slice(span.to, nextStart).trim().split(/\s+/).filter(Boolean).slice(0, 4).map(clean);
      for (let v = 0; v < words.length; v += 1) {
        const word = words[v].toLowerCase();
        if (/^[\p{L}]{4,}ed$/u.test(word) && !TAG_FORMS.has(word)) {
          const subject = v === 0 ? subjectLength(words, 1, 1) : subjectLength(words, v - 1, -1);
          if (subject) return word;
        }
      }
    }
    const before = text.slice(prevEnd, span.from).trim();
    if (/[,:]$/.test(before)) {
      const words = before.slice(0, -1).trim().split(/\s+/).filter(Boolean).slice(-4).map(clean);
      const word = (words[words.length - 1] || '').toLowerCase();
      if (/^[\p{L}]{4,}ed$/u.test(word) && !TAG_FORMS.has(word) && subjectLength(words, words.length - 2, -1)) return word;
    }
    return null;
  }

  // -------------------------------------------------------------------
  // Words: stop list, lemmas, filters
  // -------------------------------------------------------------------

  const STOP_WORDS = new Set([
    'a', 'an', 'the', 'and', 'or', 'but', 'nor', 'so', 'yet', 'for', 'of', 'to', 'in', 'on',
    'at', 'by', 'with', 'from', 'as', 'into', 'onto', 'upon', 'about', 'over', 'under', 'than',
    'then', 'that', 'this', 'these', 'those', 'there', 'here', 'it', 'its', 'he', 'him', 'his',
    'she', 'her', 'hers', 'they', 'them', 'their', 'theirs', 'we', 'us', 'our', 'ours', 'you',
    'your', 'yours', 'i', 'me', 'my', 'mine', 'who', 'whom', 'whose', 'which', 'what', 'be',
    'is', 'am', 'are', 'was', 'were', 'been', 'being', 'have', 'has', 'had', 'having', 'do',
    'does', 'did', 'done', 'doing', 'not', 'no', 'if', 'while', 'because', 'although', 'though',
    'when', 'where', 'why', 'how', 'up', 'down', 'out', 'off', 'will', 'would', 'shall',
    'should', 'can', 'could', 'may', 'might', 'must', 's', 't', 'd', 'll', 've', 're', 'm',
    'himself', 'herself', 'themselves', 'itself', 'myself', 'yourself', 'ourselves',
    'through', 'before', 'after', 'again', 'back', 'all', 'any', 'each', 'both', 'more', 'most',
    'other', 'some', 'such', 'only', 'own', 'same', 'too', 'very', 'just', 'now', 'ever',
  ]);
  // The author's example ("just", "did", "man") must survive the default
  // filter, so the words a novelist overuses are kept off the stop list.
  for (const keep of ['just', 'did', 'do', 'does', 'done', 'now', 'back', 'again', 'very', 'only',
                      'more', 'most', 'all', 'ever', 'through', 'before', 'after', 'too', 'other', 'some', 'such', 'own', 'same', 'any', 'each', 'both']) {
    STOP_WORDS.delete(keep);
  }

  const IRREGULAR_LEMMA = {
    did: 'do', does: 'do', done: 'do', doing: 'do', went: 'go', gone: 'go', goes: 'go', going: 'go',
    was: 'be', were: 'be', is: 'be', am: 'be', are: 'be', been: 'be', being: 'be',
    had: 'have', has: 'have', having: 'have', got: 'get', gotten: 'get', gets: 'get', getting: 'get',
    made: 'make', making: 'make', makes: 'make', took: 'take', taken: 'take', taking: 'take', takes: 'take',
    came: 'come', coming: 'come', comes: 'come', saw: 'see', seen: 'see', seeing: 'see', sees: 'see',
    knew: 'know', known: 'know', knowing: 'know', knows: 'know', thought: 'think', thinking: 'think', thinks: 'think',
    said: 'say', saying: 'say', says: 'say', told: 'tell', telling: 'tell', tells: 'tell',
    felt: 'feel', feeling: 'feel', feels: 'feel', found: 'find', finding: 'find', finds: 'find',
    gave: 'give', given: 'give', giving: 'give', gives: 'give', ran: 'run', running: 'run', runs: 'run',
    held: 'hold', holding: 'hold', holds: 'hold', stood: 'stand', standing: 'stand', stands: 'stand',
    sat: 'sit', sitting: 'sit', sits: 'sit', left: 'leave', leaving: 'leave', leaves: 'leave',
    kept: 'keep', keeping: 'keep', keeps: 'keep', began: 'begin', begun: 'begin', beginning: 'begin', begins: 'begin',
    brought: 'bring', bringing: 'bring', brings: 'bring', caught: 'catch', catching: 'catch', catches: 'catch',
    fell: 'fall', fallen: 'fall', falling: 'fall', falls: 'fall', heard: 'hear', hearing: 'hear', hears: 'hear',
    let: 'let', put: 'put', set: 'set', met: 'meet', meeting: 'meet', meets: 'meet', lay: 'lie', lain: 'lie',
    lying: 'lie', lies: 'lie', spoke: 'speak', spoken: 'speak', speaking: 'speak', speaks: 'speak',
    wore: 'wear', worn: 'wear', wearing: 'wear', wears: 'wear', drew: 'draw', drawn: 'draw', drawing: 'draw', draws: 'draw',
    threw: 'throw', thrown: 'throw', throwing: 'throw', throws: 'throw', broke: 'break', broken: 'break', breaking: 'break', breaks: 'break',
    men: 'man', women: 'woman', children: 'child', feet: 'foot', teeth: 'tooth', eyes: 'eye', hands: 'hand',
    fought: 'fight', fighting: 'fight', fights: 'fight', sought: 'seek', bought: 'buy', led: 'lead', leading: 'lead', leads: 'lead',
    shook: 'shake', shaken: 'shake', shaking: 'shake', shakes: 'shake', struck: 'strike', striking: 'strike', strikes: 'strike',
    swung: 'swing', swinging: 'swing', swings: 'swing', rose: 'rise', risen: 'rise', rising: 'rise', rises: 'rise',
    woke: 'wake', woken: 'wake', waking: 'wake', wakes: 'wake', slept: 'sleep', sleeping: 'sleep', sleeps: 'sleep',
    bit: 'bite', bitten: 'bite', biting: 'bite', bites: 'bite', hid: 'hide', hidden: 'hide', hiding: 'hide', hides: 'hide',
  };

  // Words that end in -ing without being a verb form.
  const ING_WORDS = new Set([
    'thing', 'anything', 'nothing', 'something', 'everything', 'king', 'ring', 'sing', 'bring',
    'spring', 'morning', 'evening', 'during', 'ceiling', 'string', 'wing', 'sting', 'swing',
    'cling', 'fling', 'sling', 'sibling', 'darling', 'pudding', 'shilling', 'farthing', 'viking',
    'herring', 'stocking', 'dumpling', 'gosling', 'duckling', 'earring', 'lightning', 'offspring',
    'clothing', 'bedding', 'ceiling', 'landing', 'wedding', 'crossing', 'opening', 'warning',
  ]);

  /* A light stem: possessives, plurals, -ed and -ing. The vocabulary of the
     text itself decides between `hop` and `hope` for `hoped`, so `look`,
     `looked` and `looking` group without a dictionary. */
  function stem(word) {
    let w = word.replace(/['’]s$/u, '').replace(/['’]$/u, '');
    if (IRREGULAR_LEMMA[w]) return { lemma: IRREGULAR_LEMMA[w], candidates: [] };
    if (w.length <= 3) return { lemma: w, candidates: [] };
    if (/ies$/.test(w) && w.length > 4) return { lemma: w.slice(0, -3) + 'y', candidates: [] };
    if (/ied$/.test(w) && w.length > 4) return { lemma: w.slice(0, -3) + 'y', candidates: [] };
    if (/(?:sses|shes|ches|xes|zes)$/.test(w)) return { lemma: w.slice(0, -2), candidates: [] };
    if (/ing$/.test(w) && w.length > 5 && !ING_WORDS.has(w)) return stripped(w.slice(0, -3));
    if (/ed$/.test(w) && w.length > 4) return stripped(w.slice(0, -2));
    if (/[^s]s$/.test(w) && !/(?:ss|us|is)$/.test(w)) return { lemma: w.slice(0, -1), candidates: [] };
    return { lemma: w, candidates: [] };
  }

  /* The base left after -ed/-ing. A doubled consonant undoubles (stopped →
     stop). A short base ending consonant-vowel-consonant would have doubled
     if it were the real word, so it had a silent e (hoped → hope, taking →
     take); `open` and `visit` keep their ending because the vowel is `e` or
     the base is long. */
  const DOUBLE_BASES = new Set(['add', 'egg', 'err', 'ebb', 'odd', 'buzz', 'fizz', 'jazz', 'fuzz', 'putt', 'mitt']);

  function stripped(base) {
    const doubled = /([^aeiou])\1$/.test(base) && !/(?:ll|ss|ff|zz)$/.test(base) && !DOUBLE_BASES.has(base);
    let lemma = base;
    if (doubled) lemma = base.slice(0, -1);
    else if (base.length <= 4 && /[^aeiou][aiou][^aeiouwxy]$/.test(base)) lemma = base + 'e';
    return { lemma, candidates: [base, base + 'e', doubled ? base.slice(0, -1) : null].filter(Boolean) };
  }

  const FILTER_WORDS = new Set([
    'see', 'feel', 'hear', 'notice', 'realise', 'realize', 'seem', 'watch', 'wonder', 'think',
    'know', 'decide', 'remember', 'look', 'sound', 'smell', 'touch', 'sense', 'note', 'observe', 'find',
  ]);

  // -------------------------------------------------------------------
  // Analysis of one paragraph, and of one chapter
  // -------------------------------------------------------------------

  function emptyResult() {
    return {
      // 2 adds syllables and the passive counts; 3 adds dialogue by speaker;
      // 4 leaves pending suggestions out and counts proposed words apart.
      // The insights panel caches chapter results by file and version, so
      // the bump is what makes a cached chapter re-measure instead of
      // reporting a score of zero.
      schema: 4,
      chars: 0, charsNoSpace: 0, words: 0, wordChars: 0, paragraphs: 0, headings: 0, suggestedWords: 0,
      syllables: 0, longWords: 0, proseWordChars: 0,
      passiveSentences: 0, passiveHits: 0, passiveAgents: 0, passiveForms: {},
      sentences: 0, sentenceWords: 0, tiers: TIERS.map(() => 0), lengths: {},
      longest: { words: 0, text: '', paragraph: -1 },
      vocab: {}, caps: {}, lower: {},
      dialogue: { words: 0, lines: 0, lineWordsMax: 0, longestRun: 0, paragraphs: 0 },
      tags: {}, tagAdverbs: {}, taggedLines: 0, beats: 0, candidates: {},
      speakerWords: {}, speakerLines: {},
      phrases: {}, adverbs: {}, adverbCount: 0, filters: {}, openers: {}, names: {},
    };
  }

  function bump(map, key, by = 1) {
    map[key] = (map[key] || 0) + by;
  }

  /* One paragraph's spans, for the editor lenses and for counting. */
  function analyzeParagraph(text, state = {}, options = {}) {
    const style = options.dialogue || 'double';
    const words = [];
    WORD_RE.lastIndex = 0;
    let match;
    while ((match = WORD_RE.exec(text))) {
      words.push({ from: match.index, to: match.index + match[0].length, text: match[0] });
    }
    const sentences = sentenceSpans(text).map(span => {
      const count = words.filter(word => word.from >= span.from && word.from < span.to).length;
      return { ...span, words: count, tier: count ? tierIndex(count) : -1 };
    }).filter(span => span.words > 0);
    const spoken = dialogueSpans(text, Boolean(state.carry), style);
    const tags = [];
    const candidates = [];
    let prevTaggedAfter = false;
    spoken.spans.forEach((span, index) => {
      const prevEnd = index ? spoken.spans[index - 1].to : 0;
      const nextStart = index + 1 < spoken.spans.length ? spoken.spans[index + 1].from : text.length;
      const tag = tagFor(text, span, prevEnd, nextStart, prevTaggedAfter);
      prevTaggedAfter = Boolean(tag && tag.side === 'after');
      if (tag) tags.push({ ...tag, span });
      else {
        const candidate = candidateFor(text, span, prevEnd, nextStart);
        if (candidate) candidates.push({ form: candidate, span });
      }
    });
    const passive = [];
    for (const sentence of sentences) {
      for (const span of passiveSpans(words, sentence.from, sentence.to, text)) {
        passive.push(span);
      }
    }
    return { words, sentences, dialogue: spoken.spans, tags, candidates,
             passive, carry: spoken.carry };
  }

  function inSpans(offset, spans) {
    return spans.some(span => offset >= span.from && offset < span.to);
  }

  /* Which quotation marks a text uses for speech: the British single
     convention when opening single quotes clearly outnumber double ones. */
  function detectDialogueStyle(text) {
    const source = String(text || '');
    const doubles = (source.match(/(?:^|[\s(\[—–-])["“]/gm) || []).length;
    const singles = (source.match(/(?:^|[\s(\[—–-])[‘']\S/gm) || []).length;
    return singles > doubles * 2 && singles >= 3 ? 'single' : 'double';
  }

  /* Measure one chapter of Markdown. `options.names` lists world names to
     count; `options.dialogue` is 'double', 'single' or 'auto' (the default,
     decided from the chapter's own quotation marks). */
  function analyze(markdown, options = {}) {
    const result = emptyResult();
    const blocks = plainBlocks(markdown);
    result.suggestedWords = suggestedWordCount(markdown);
    const wanted = options.dialogue === 'single' || options.dialogue === 'double' ? options.dialogue
      : detectDialogueStyle(blocks.map(block => block.text).join('\n'));
    options = { ...options, dialogue: wanted };
    result.dialogueStyle = wanted;
    // Adverbs are counted in the book's language (isAdverb).
    const language = options.language || 'en';
    const texts = blocks.map(block => stripInlineMarkup(block.text));
    /* A world holds thousands of named things and a chapter mentions a
       handful of them. Matching every name against every paragraph cost
       more than the whole of the rest of the analysis, so a name only earns
       an expression when its first word is somewhere in this chapter —
       without that word the name cannot match any paragraph, so the counts
       are the same either way. */
    const present = new Set();
    for (const text of texts) for (const token of text.match(WORD_RE) || []) present.add(token);
    const names = (Array.isArray(options.names) ? options.names.filter(Boolean) : [])
      .filter(name => {
        const first = (String(name).match(WORD_RE) || [])[0];
        return Boolean(first) && present.has(first);
      });
    const nameRes = names.map(name => ({ name, re: new RegExp(`(?<![\\p{L}\\p{N}])${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}])`, 'gu') }));
    const speakerOf = speakerResolver(options.speakers);
    let state = { carry: false };
    let run = 0;
    const stems = new Map();
    blocks.forEach((block, index) => {
      const text = texts[index];
      result.chars += text.length;
      result.charsNoSpace += text.replace(/\s/g, '').length;
      for (const { name, re } of nameRes) {
        const hits = (text.match(re) || []).length;
        if (hits) bump(result.names, name, hits);
      }
      if (block.kind === 'heading') {
        result.headings += 1;
        const words = text.match(WORD_RE) || [];
        result.words += words.length;
        for (const word of words) result.wordChars += wordChars(word);
        // Deliberately no syllables here. Readability is measured over
        // sentences, and a chapter title is not one: counting its words in
        // the numerator while its (absent) sentences stayed out of the
        // denominator would move the score for the length of the title.
        return;
      }
      result.paragraphs += 1;
      const para = analyzeParagraph(text, state, options);
      state = { carry: para.carry };
      result.words += para.words.length;
      const starts = new Set(para.sentences.map(sentence => para.words.find(word => word.from >= sentence.from)?.from));
      for (const word of para.words) {
        const letters = wordChars(word.text);
        result.wordChars += letters;
        // Prose only, to pair with `sentences` in the readability scores.
        result.proseWordChars += letters;
        const lower = word.text.toLowerCase();
        bump(result.vocab, lower);
        // A capital away from a sentence (or quotation) start is a name.
        const afterOpener = word.from > 0 && OPENERS.test(text[word.from - 1]);
        if (!isUpper(word.text[0])) bump(result.lower, lower);
        else if (!starts.has(word.from) && !afterOpener && !/^I$/.test(word.text)) bump(result.caps, lower);
        if (isAdverb(lower, language)) { bump(result.adverbs, lower); result.adverbCount += 1; }
        const beats = syllables(word.text);
        result.syllables += beats;
        // "Polysyllabic" in the readability literature is three or more.
        if (beats >= 3) result.longWords += 1;
      }
      for (const span of para.passive) {
        result.passiveHits += 1;
        if (span.agent) result.passiveAgents += 1;
        bump(result.passiveForms, `${span.be} ${span.participle}`);
      }
      for (const sentence of para.sentences) {
        if (para.passive.some(span => span.from >= sentence.from && span.from < sentence.to)) {
          result.passiveSentences += 1;
        }
      }
      for (const sentence of para.sentences) {
        result.sentences += 1;
        result.sentenceWords += sentence.words;
        result.tiers[sentence.tier] += 1;
        bump(result.lengths, Math.min(sentence.words, 200));
        if (sentence.words > result.longest.words) {
          result.longest = { words: sentence.words, text: text.slice(sentence.from, sentence.to).slice(0, 400), paragraph: index };
        }
        const first = para.words.find(word => word.from >= sentence.from);
        if (first) bump(result.openers, first.text.toLowerCase());
        const tokens = para.words.filter(word => word.from >= sentence.from && word.from < sentence.to).map(word => word.text.toLowerCase());
        for (const size of [3, 4]) {
          for (let i = 0; i + size <= tokens.length; i += 1) {
            const gram = tokens.slice(i, i + size);
            if (gram.every(token => STOP_WORDS.has(token))) continue;
            bump(result.phrases, gram.join(' '));
          }
        }
      }
      const spokenWords = para.words.filter(word => inSpans(word.from, para.dialogue)).length;
      result.dialogue.words += spokenWords;
      result.dialogue.lines += para.dialogue.length;
      if (para.dialogue.length) {
        result.dialogue.paragraphs += 1;
        run += 1;
        result.dialogue.longestRun = Math.max(result.dialogue.longestRun, run);
      } else {
        run = 0;
      }
      for (const span of para.dialogue) {
        const count = para.words.filter(word => word.from >= span.from && word.from < span.to).length;
        result.dialogue.lineWordsMax = Math.max(result.dialogue.lineWordsMax, count);
      }
      for (const tag of para.tags) {
        bump(result.tags, tag.form);
        result.taggedLines += 1;
        if (tag.adverb) bump(result.tagAdverbs, `${tag.form} ${tag.adverb}`);
      }
      // A paragraph of dialogue is one speaker's, the first its tags name.
      if (para.dialogue.length && speakerOf) {
        const speaker = para.tags.map(tag => speakerOf(tag.subject)).find(Boolean);
        if (speaker) {
          bump(result.speakerWords, speaker, spokenWords);
          bump(result.speakerLines, speaker, para.dialogue.length);
        }
      }
      result.beats += para.dialogue.length - para.tags.length - para.candidates.length;
      for (const candidate of para.candidates) bump(result.candidates, candidate.form);
    });
    // Filter words are counted by lemma once the vocabulary is known.
    for (const [form, count] of Object.entries(result.vocab)) {
      const { lemma } = stem(form);
      if (FILTER_WORDS.has(lemma)) bump(result.filters, lemma, count);
    }
    // Phrases only matter when repeated; drop the singletons so a chapter
    // result stays small enough to cache and merge.
    for (const [gram, count] of Object.entries(result.phrases)) if (count < 2) delete result.phrases[gram];
    return result;
  }

  /* Which character a tag's subject names: the name, an alias, or a first
     name no other character shares. `she`, `the guard` and unknown names
     name nobody. `speakers` is [[name, ...aliases], …]. */
  function speakerResolver(speakers) {
    if (!Array.isArray(speakers) || !speakers.length) return null;
    const exact = new Map(), first = new Map();
    for (const row of speakers) {
      const [name, ...aliases] = (Array.isArray(row) ? row : [row]).map(value => String(value || '').trim()).filter(Boolean);
      if (!name) continue;
      for (const form of [name, ...aliases]) exact.set(form.toLowerCase(), name);
      const given = name.split(/\s+/)[0].toLowerCase();
      if (given !== name.toLowerCase()) first.set(given, first.has(given) && first.get(given) !== name ? null : name);
    }
    return subject => {
      const words = String(subject || '').toLowerCase().split(/\s+/).filter(Boolean);
      if (!words.length) return null;
      for (let from = 0; from < words.length; from += 1) {
        const tail = words.slice(from).join(' ');
        if (exact.has(tail)) return exact.get(tail);
      }
      const last = words[words.length - 1];
      return first.get(last) || first.get(words[0]) || null;
    };
  }

  /* Add chapter results into a book, or books into a series. */
  function merge(results) {
    const total = emptyResult();
    /* Readability and the passive rate are derived from these totals, not
       averaged from the chapters: a book's Flesch score is its own words
       over its own sentences, which is not the mean of per-chapter scores
       once the chapters differ in length. */
    const numeric = ['chars', 'charsNoSpace', 'words', 'wordChars', 'paragraphs', 'headings', 'suggestedWords',
                     'sentences', 'sentenceWords', 'taggedLines', 'beats', 'adverbCount',
                     'syllables', 'longWords', 'proseWordChars',
                     'passiveSentences', 'passiveHits', 'passiveAgents'];
    const maps = ['lengths', 'vocab', 'caps', 'lower', 'tags', 'tagAdverbs', 'candidates', 'phrases', 'adverbs', 'filters', 'openers', 'names', 'passiveForms',
                  'speakerWords', 'speakerLines'];
    for (const result of results) {
      if (!result) continue;
      if (result.dialogueStyle === 'single') total.dialogueStyle = total.dialogueStyle === 'double' ? 'mixed' : 'single';
      else if (result.dialogueStyle === 'double') total.dialogueStyle = total.dialogueStyle === 'single' ? 'mixed' : 'double';
      for (const key of numeric) total[key] += Number(result[key] || 0);
      result.tiers.forEach((count, index) => { total.tiers[index] += count; });
      for (const key of maps) for (const [name, count] of Object.entries(result[key] || {})) bump(total[key], name, count);
      if (result.longest.words > total.longest.words) total.longest = { ...result.longest };
      total.dialogue.words += result.dialogue.words;
      total.dialogue.lines += result.dialogue.lines;
      total.dialogue.paragraphs += result.dialogue.paragraphs;
      total.dialogue.lineWordsMax = Math.max(total.dialogue.lineWordsMax, result.dialogue.lineWordsMax);
      total.dialogue.longestRun = Math.max(total.dialogue.longestRun, result.dialogue.longestRun);
    }
    return total;
  }

  // -------------------------------------------------------------------
  // Derived tables
  // -------------------------------------------------------------------

  function ratio(a, b) {
    return b ? a / b : 0;
  }

  function medianLength(lengths, sentences) {
    if (!sentences) return 0;
    const half = sentences / 2;
    let seen = 0;
    const keys = Object.keys(lengths).map(Number).sort((a, b) => a - b);
    for (const length of keys) {
      seen += lengths[length];
      if (seen >= half) return length;
    }
    return keys[keys.length - 1] || 0;
  }

  /* Group the vocabulary by lemma, keeping every inflected form so the
     table can read `look (looked, looking)`. */
  function isProperNoun(form, caps, lower) {
    return (caps[form] || 0) > 0 && !(lower[form] || 0);
  }

  function lemmaGroups(vocab, { includeStopWords = false, ignore = [], minLength = 2, caps = {}, lower = {} } = {}) {
    const ignored = new Set((ignore || []).map(word => String(word).toLowerCase()));
    const forms = Object.keys(vocab);
    const present = new Set(forms);
    const groups = new Map();
    for (const form of forms) {
      if (form.length < minLength || /^\p{N}+$/u.test(form)) continue;
      if (isProperNoun(form, caps, lower)) continue;
      if (!includeStopWords && STOP_WORDS.has(form)) continue;
      const stemmed = stem(form);
      let lemma = stemmed.lemma;
      for (const candidate of stemmed.candidates) if (present.has(candidate)) { lemma = candidate; break; }
      if (!includeStopWords && STOP_WORDS.has(lemma)) continue;
      if (ignored.has(lemma) || ignored.has(form)) continue;
      const group = groups.get(lemma) || { lemma, count: 0, forms: {} };
      group.count += vocab[form];
      group.forms[form] = vocab[form];
      groups.set(lemma, group);
    }
    return Array.from(groups.values()).sort((a, b) => b.count - a.count || a.lemma.localeCompare(b.lemma));
  }

  /* Every word the scope uses, as yWriter's word list and Scrivener's
     text statistics give it: each written form with its uses in all, per
     1,000 words, how many of the chapters use it and its count in each.
     `chapters` are measured results ({ result }) in reading order. Names
     keep their capital; the common grammatical words leave with `common`
     false. One pass over the chapters' vocabularies, so a 200,000-word
     book (some 20,000 forms) lists in a few milliseconds. */
  function wordUsage(chapters, { common = false, ignore = [], query = '', sort = 'count', chapter = -1 } = {}) {
    const ignored = new Set((ignore || []).map(word => String(word).toLowerCase()));
    const needle = String(query || '').trim().toLowerCase();
    const results = (chapters || []).map(row => row.result || row);
    const caps = {};
    const lower = {};
    const rows = new Map();
    let words = 0;
    results.forEach((result, index) => {
      if (chapter >= 0 && index !== chapter) return;
      words += result.words || 0;
      for (const [form, count] of Object.entries(result.vocab || {})) {
        let row = rows.get(form);
        if (!row) { row = { word: form, total: 0, counts: results.map(() => 0) }; rows.set(form, row); }
        row.total += count;
        row.counts[index] += count;
      }
      for (const [form, count] of Object.entries(result.caps || {})) caps[form] = (caps[form] || 0) + count;
      for (const [form, count] of Object.entries(result.lower || {})) lower[form] = (lower[form] || 0) + count;
    });
    const distinct = rows.size;
    const kept = [];
    for (const row of rows.values()) {
      if (/^\p{N}+$/u.test(row.word) || ignored.has(row.word)) continue;
      if (!common && STOP_WORDS.has(row.word)) continue;
      if (needle && !row.word.includes(needle)) continue;
      const name = isProperNoun(row.word, caps, lower);
      kept.push({
        word: name ? row.word.charAt(0).toUpperCase() + row.word.slice(1) : row.word,
        total: row.total, per1000: words ? Math.round(row.total / words * 10000) / 10 : 0,
        chapters: row.counts.filter(count => count > 0).length, counts: row.counts, name,
      });
    }
    const order = {
      count: (a, b) => b.total - a.total || a.word.localeCompare(b.word),
      rare: (a, b) => a.total - b.total || a.word.localeCompare(b.word),
      alpha: (a, b) => a.word.localeCompare(b.word),
      spread: (a, b) => b.chapters - a.chapters || b.total - a.total || a.word.localeCompare(b.word),
    };
    kept.sort(order[sort] || order.count);
    return { rows: kept, words, distinct };
  }

  /* The word list as CSV rows: a column per chapter after the totals. */
  function wordUsageRows(usage, titles) {
    return [['Word', 'Uses', 'Per 1,000 words', 'Chapters using it', ...titles],
      ...usage.rows.map(row => [row.word, row.total, row.per1000, row.chapters, ...row.counts])];
  }

  function rankedRows(map, limit) {
    return Object.entries(map).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, limit).map(([key, count]) => ({ key, count }));
  }

  /* Everything the Insights panel shows for one scope. */
  /* Where a Reading Ease score sits, in words rather than a bare number.
     The bands are the ones Flesch published; the prose most novels are
     written in lands in "plain" or "fairly plain". */
  const EASE_BANDS = Object.freeze([
    { min: 90, label: 'Very plain', note: 'a young reader follows it easily' },
    { min: 80, label: 'Plain', note: 'conversational' },
    { min: 70, label: 'Fairly plain', note: 'where most popular fiction sits' },
    { min: 60, label: 'Standard', note: 'where most published prose sits' },
    { min: 50, label: 'Fairly dense', note: 'longer sentences or longer words' },
    { min: 30, label: 'Dense', note: 'demanding; usual for academic writing' },
    { min: -Infinity, label: 'Very dense', note: 'hard going for most readers' },
  ]);

  function easeBand(score) {
    return EASE_BANDS.find(band => score >= band.min) || EASE_BANDS[EASE_BANDS.length - 1];
  }

  /* The three scores, from this scope's own totals.
     Flesch Reading Ease and Flesch-Kincaid Grade both read the syllable
     estimate; the Automated Readability Index reads letters instead, so a
     wide gap between the grades is a sign the syllable estimate is
     struggling -- invented names, mostly. */
  function readability(result) {
    const words = result.sentenceWords;
    const sentences = result.sentences;
    if (!words || !sentences) {
      return { ease: 0, easeBand: '', easeNote: '', grade: 0, ari: 0,
               wordsPerSentence: 0, syllablesPerWord: 0, lettersPerWord: 0,
               longWordShare: 0, estimated: true, measurable: false };
    }
    const perSentence = words / sentences;
    const perWord = result.syllables / words;
    const letters = result.proseWordChars / words;
    const ease = 206.835 - 1.015 * perSentence - 84.6 * perWord;
    const band = easeBand(ease);
    const round = (value, places = 1) => {
      const factor = 10 ** places;
      return Math.round(value * factor) / factor;
    };
    return {
      ease: round(ease),
      easeBand: band.label,
      easeNote: band.note,
      grade: round(0.39 * perSentence + 11.8 * perWord - 15.59),
      ari: round(4.71 * letters + 0.5 * perSentence - 21.43),
      wordsPerSentence: round(perSentence),
      syllablesPerWord: round(perWord, 2),
      lettersPerWord: round(letters, 2),
      longWordShare: round(result.longWords / words * 100),
      // Said on every surface that shows a score.
      estimated: true,
      measurable: true,
    };
  }

  function passiveSummary(result, limit = 20) {
    const share = value => Math.round(value * 1000) / 10;
    return {
      sentences: result.passiveSentences,
      hits: result.passiveHits,
      share: share(ratio(result.passiveSentences, result.sentences)),
      per1000: result.sentenceWords
        ? Math.round(result.passiveHits / result.sentenceWords * 10000) / 10 : 0,
      // A passive with a named agent ("was taken by the guard") is a choice;
      // one without ("was taken") is the one that hides who acted.
      agents: result.passiveAgents,
      agentless: Math.max(0, result.passiveHits - result.passiveAgents),
      agentlessShare: share(ratio(result.passiveHits - result.passiveAgents,
                                  result.passiveHits)),
      rows: rankedRows(result.passiveForms, limit),
    };
  }

  function summarize(result, options = {}) {
    const limit = options.limit || 40;
    const words = result.words;
    const per1000 = count => words ? Math.round(count / words * 10000) / 10 : 0;
    const tagTotal = Object.values(result.tags).reduce((sum, count) => sum + count, 0);
    const properNouns = Object.keys(result.vocab).filter(form => isProperNoun(form, result.caps, result.lower))
      .map(form => ({ key: form, count: result.vocab[form] })).sort((a, b) => b.count - a.count || a.key.localeCompare(b.key)).slice(0, limit);
    const reused = lemmaGroups(result.vocab, { ...options, caps: result.caps, lower: result.lower }).slice(0, limit).map(group => ({
      ...group, per1000: per1000(group.count),
      label: group.lemma + (Object.keys(group.forms).filter(form => form !== group.lemma).length
        ? ` (${Object.keys(group.forms).filter(form => form !== group.lemma).sort().join(', ')})` : ''),
    }));
    return {
      overview: {
        words, suggestedWords: result.suggestedWords || 0, chars: result.chars, charsNoSpace: result.charsNoSpace,
        sentences: result.sentences, paragraphs: result.paragraphs, headings: result.headings,
        avgWordChars: Math.round(ratio(result.wordChars, words) * 100) / 100,
        avgSentenceWords: Math.round(ratio(result.sentenceWords, result.sentences) * 10) / 10,
        medianSentenceWords: medianLength(result.lengths, result.sentences),
        avgParagraphWords: Math.round(ratio(result.sentenceWords, result.paragraphs) * 10) / 10,
        avgParagraphSentences: Math.round(ratio(result.sentences, result.paragraphs) * 100) / 100,
        pages: Math.round(words / 250 * 10) / 10,
        readingMinutes: Math.round(words / 250),
        longest: result.longest,
        dialogueShare: Math.round(ratio(result.dialogue.words, result.sentenceWords) * 1000) / 10,
      },
      tiers: TIERS.map((tier, index) => ({
        label: tier.label, count: result.tiers[index],
        share: Math.round(ratio(result.tiers[index], result.sentences) * 10000) / 100,
      })),
      reused,
      dialogue: {
        words: result.dialogue.words, narrativeWords: Math.max(0, result.sentenceWords - result.dialogue.words),
        share: Math.round(ratio(result.dialogue.words, result.sentenceWords) * 1000) / 10,
        lines: result.dialogue.lines,
        avgLineWords: Math.round(ratio(result.dialogue.words, result.dialogue.lines) * 10) / 10,
        longestLineWords: result.dialogue.lineWordsMax,
        longestRun: result.dialogue.longestRun,
        paragraphs: result.dialogue.paragraphs,
        taggedShare: Math.round(ratio(result.taggedLines, result.dialogue.lines) * 1000) / 10,
        beats: result.beats,
        attributedShare: Math.round(ratio(Object.values(result.speakerWords || {}).reduce((sum, n) => sum + n, 0), result.dialogue.words) * 1000) / 10,
      },
      speakers: rankedRows(result.speakerWords || {}, limit).map(row => ({
        name: row.key, words: row.count, lines: (result.speakerLines || {})[row.key] || 0,
        share: Math.round(ratio(row.count, result.dialogue.words) * 1000) / 10,
      })),
      tags: rankedRows(result.tags, limit).map(row => ({
        tag: row.key, count: row.count, share: Math.round(ratio(row.count, tagTotal) * 10000) / 100,
      })),
      tagTotal,
      tagAdverbs: rankedRows(result.tagAdverbs, 20),
      candidates: rankedRows(result.candidates, 20),
      phrases: Object.entries(result.phrases).filter(([, count]) => count >= 3)
        .sort((a, b) => b[1] - a[1] || b[0].length - a[0].length).slice(0, 30).map(([key, count]) => ({ key, count })),
      adverbs: { count: result.adverbCount, per1000: per1000(result.adverbCount), rows: rankedRows(result.adverbs, 20) },
      filters: rankedRows(result.filters, 20).map(row => ({ ...row, per1000: per1000(row.count) })),
      openers: rankedRows(result.openers, 15).map(row => ({ ...row, share: Math.round(ratio(row.count, result.sentences) * 1000) / 10 })),
      names: rankedRows(result.names, limit),
      properNouns,
      readability: readability(result),
      passive: passiveSummary(result, 20),
    };
  }

  // -------------------------------------------------------------------
  // Report tables (CSV and Markdown), the same for every scope
  // -------------------------------------------------------------------

  function csvCell(value) {
    const text = String(value ?? '');
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }

  function csv(rows) {
    return rows.map(row => row.map(csvCell).join(',')).join('\n') + '\n';
  }

  /* The author's spreadsheet, one table per sheet. `columns` are the
     per-book summaries (id → summary) laid beside the whole. */
  function reportTables(summary, columns = []) {
    const heads = columns.map(column => column.title);
    const tables = {};
    tables['01 corpus metrics'] = [['Metric', 'Value'], ...Object.entries(summary.overview)
      .filter(([key]) => key !== 'longest').map(([key, value]) => [key, value])];
    tables['02 sentence length'] = [['Tier', 'Sentence count', '% of all sentences', ...heads],
      ...summary.tiers.map((tier, index) => [tier.label, tier.count, tier.share,
        ...columns.map(column => column.summary.tiers[index].share)])];
    tables['03 reused words'] = [['Rank', 'Word', 'Forms', 'Total', 'Per 1,000 words', ...heads],
      ...summary.reused.map((row, index) => [index + 1, row.lemma, Object.keys(row.forms).sort().join(' '), row.count, row.per1000,
        ...columns.map(column => (column.summary.reused.find(item => item.lemma === row.lemma) || {}).count || 0)])];
    tables['04 dialogue'] = [['Metric', 'Value', ...heads], ...Object.entries(summary.dialogue)
      .map(([key, value]) => [key, value, ...columns.map(column => column.summary.dialogue[key])])];
    tables['05 dialogue tags'] = [['Rank', 'Dialogue tag', 'Total', '% of all dialogue tags', ...heads],
      ...summary.tags.map((row, index) => [index + 1, row.tag, row.count, row.share,
        ...columns.map(column => (column.summary.tags.find(item => item.tag === row.tag) || {}).count || 0)])];
    tables['06 names'] = [['Name', 'Mentions', ...heads], ...summary.names.map(row => [row.key, row.count,
      ...columns.map(column => (column.summary.names.find(item => item.key === row.key) || {}).count || 0)]),
      ...summary.properNouns.filter(row => !summary.names.some(name => name.key.toLowerCase() === row.key)).map(row => [row.key, row.count,
        ...columns.map(column => (column.summary.properNouns.find(item => item.key === row.key) || {}).count || 0)])];
    tables['07 phrases'] = [['Phrase', 'Count'], ...summary.phrases.map(row => [row.key, row.count])];
    tables['08 adverbs'] = [['Adverb', 'Count'], ...summary.adverbs.rows.map(row => [row.key, row.count])];
    tables['09 filter words'] = [['Word', 'Count', 'Per 1,000 words'], ...summary.filters.map(row => [row.key, row.count, row.per1000])];
    tables['10 sentence openers'] = [['Opener', 'Count', '% of sentences'], ...summary.openers.map(row => [row.key, row.count, row.share])];
    const read = summary.readability;
    tables['11 readability'] = [['Measure', 'Value', ...heads],
      ['Flesch Reading Ease', read.ease, ...columns.map(c => c.summary.readability.ease)],
      ['Reading Ease band', read.easeBand, ...columns.map(c => c.summary.readability.easeBand)],
      ['Flesch-Kincaid Grade', read.grade, ...columns.map(c => c.summary.readability.grade)],
      ['Automated Readability Index', read.ari, ...columns.map(c => c.summary.readability.ari)],
      ['Words per sentence', read.wordsPerSentence, ...columns.map(c => c.summary.readability.wordsPerSentence)],
      ['Syllables per word (estimated)', read.syllablesPerWord, ...columns.map(c => c.summary.readability.syllablesPerWord)],
      ['Letters per word', read.lettersPerWord, ...columns.map(c => c.summary.readability.lettersPerWord)],
      ['Words of three syllables or more, %', read.longWordShare, ...columns.map(c => c.summary.readability.longWordShare)]];
    const passive = summary.passive;
    tables['12 passive voice'] = [['Measure', 'Value', ...heads],
      ['Sentences with a passive', passive.sentences, ...columns.map(c => c.summary.passive.sentences)],
      ['% of sentences', passive.share, ...columns.map(c => c.summary.passive.share)],
      ['Passive constructions', passive.hits, ...columns.map(c => c.summary.passive.hits)],
      ['Per 1,000 words', passive.per1000, ...columns.map(c => c.summary.passive.per1000)],
      ['With a named agent', passive.agents, ...columns.map(c => c.summary.passive.agents)],
      ['Without one', passive.agentless, ...columns.map(c => c.summary.passive.agentless)]];
    tables['13 passive forms'] = [['Construction', 'Count'],
      ...passive.rows.map(row => [row.key, row.count])];
    return tables;
  }

  function markdownTable(rows) {
    if (!rows.length) return '';
    const head = rows[0];
    const lines = [`| ${head.join(' | ')} |`, `| ${head.map(() => '---').join(' | ')} |`];
    for (const row of rows.slice(1)) lines.push(`| ${row.map(cell => String(cell ?? '').replace(/\|/g, '\\|')).join(' | ')} |`);
    return lines.join('\n');
  }

  // -------------------------------------------------------------------
  // Parts of speech, for the Parts of speech lens
  // -------------------------------------------------------------------

  /* A light English tagger: closed-class words (articles, pronouns,
     prepositions, auxiliaries) are never tinted, a few hundred common
     verbs and adjectives are known by name, and the rest is decided by
     the word before it and by its ending. It is a writer's lens, not a
     parser: it is right about most words of ordinary prose and says
     nothing about the words it cannot place. */
  const POS_CLOSED = new Set([
    ...STOP_WORDS, 'just', 'did', 'do', 'does', 'done', 'doing', 'now', 'back', 'again', 'very',
    'only', 'more', 'most', 'all', 'ever', 'through', 'before', 'after', 'too', 'other', 'some',
    'such', 'own', 'same', 'any', 'each', 'both', 'these', 'those', 'every', 'another', 'either',
    'neither', 'many', 'much', 'few', 'several', 'none', 'nobody', 'nothing', 'someone', 'somebody',
    'something', 'everyone', 'everybody', 'everything', 'anyone', 'anybody', 'anything', 'one',
    'among', 'against', 'across', 'along', 'around', 'behind', 'below', 'beneath', 'beside',
    'besides', 'between', 'beyond', 'despite', 'inside', 'outside', 'toward', 'towards', 'until',
    'unless', 'within', 'without', 'whether', 'since', 'till', 'per', 'via', 'amid', 'onto', 'unto',
    'whoever', 'whatever', 'whichever', 'wherever', 'whenever', 'oh', 'ah', 'yes', 'aye', 'nay',
    'am', 'ain\'t', 'let\'s', 'past', 'near', 'like',
  ]);
  const POS_DETERMINERS = new Set([...DETERMINERS, 'these', 'those', 'no', 'any', 'many', 'much',
    'few', 'several', 'all', 'such', 'what', 'which', 'whose', 'either', 'neither', 'more', 'most']);
  const POS_PREPOSITIONS = new Set(['of', 'in', 'on', 'at', 'by', 'with', 'from', 'into', 'onto',
    'upon', 'about', 'over', 'under', 'through', 'across', 'along', 'around', 'behind', 'below',
    'beneath', 'beside', 'between', 'beyond', 'among', 'against', 'toward', 'towards', 'within',
    'without', 'for', 'after', 'before', 'like', 'near', 'past', 'than']);
  const POS_SUBJECTS = new Set(['i', 'he', 'she', 'we', 'they', 'you', 'it', 'who', 'that', 'which']);
  const POS_VERB_TRIGGERS = new Set(['to', 'will', 'would', 'shall', 'should', 'can', 'could',
    'may', 'might', 'must', 'did', 'do', 'does', 'didn\'t', 'don\'t', 'doesn\'t', 'won\'t',
    'wouldn\'t', 'can\'t', 'couldn\'t', 'shouldn\'t', 'mustn\'t', 'let']);
  const POS_HAVE_BE = new Set(['is', 'are', 'was', 'were', 'be', 'been', 'being', 'am', 'has',
    'have', 'had', 'having', 'isn\'t', 'wasn\'t', 'weren\'t', 'aren\'t', 'hasn\'t', 'hadn\'t',
    'haven\'t']);
  // Words that are adverbs wherever they stand (the -ly words are found by
  // their ending). `so`, `up`, `well` and the like are left out: they are
  // as often something else.
  const POS_ADVERBS = new Set(['never', 'always', 'often', 'sometimes', 'soon', 'already', 'also',
    'almost', 'even', 'ever', 'just', 'quite', 'rather', 'perhaps', 'maybe', 'then', 'now', 'here',
    'there', 'away', 'again', 'once', 'twice', 'too', 'very', 'together', 'instead', 'indeed',
    'afterwards', 'later', 'today', 'tonight', 'tomorrow', 'yesterday', 'forward', 'forwards',
    'onward', 'upward', 'downward', 'inward', 'outward', 'homeward', 'somewhere', 'anywhere',
    'everywhere', 'nowhere', 'abroad', 'aside', 'ahead', 'apart', 'aloud', 'anyway', 'otherwise',
    'meanwhile', 'seldom', 'thus', 'hence']);
  const POS_VERBS = [
    'be', 'have', 'do', 'go', 'get', 'make', 'take', 'come', 'see', 'know', 'think', 'look',
    'want', 'give', 'use', 'find', 'tell', 'ask', 'work', 'seem', 'feel', 'try', 'leave', 'call',
    'keep', 'let', 'begin', 'help', 'show', 'hear', 'play', 'run', 'move', 'live', 'believe',
    'hold', 'bring', 'happen', 'write', 'sit', 'stand', 'lose', 'pay', 'meet', 'include',
    'continue', 'set', 'learn', 'change', 'lead', 'understand', 'watch', 'follow', 'stop',
    'create', 'speak', 'read', 'spend', 'grow', 'open', 'walk', 'win', 'offer', 'remember',
    'love', 'consider', 'appear', 'buy', 'wait', 'serve', 'die', 'send', 'expect', 'build',
    'stay', 'fall', 'cut', 'reach', 'kill', 'remain', 'raise', 'pass', 'sell', 'decide',
    'return', 'explain', 'hope', 'carry', 'break', 'receive', 'agree', 'pull', 'push', 'turn',
    'put', 'mean', 'become', 'say', 'need', 'start', 'drop', 'sleep', 'wake', 'rise', 'ride',
    'fly', 'swim', 'climb', 'cross', 'throw', 'catch', 'draw', 'drink', 'eat', 'fight', 'hide',
    'hit', 'hurt', 'join', 'jump', 'kneel', 'kiss', 'knock', 'laugh', 'lie', 'lift', 'listen',
    'nod', 'reply', 'rest', 'rush', 'scream', 'search', 'seize', 'shake', 'shine', 'shoot',
    'shout', 'shut', 'sigh', 'sing', 'sink', 'slip', 'smile', 'stare', 'step', 'strike',
    'swing', 'tear', 'touch', 'travel', 'tremble', 'wander', 'wear', 'whisper', 'wish',
    'wonder', 'wrap', 'yell', 'gaze', 'glance', 'grab', 'grin', 'frown', 'lean', 'reach',
    'cry', 'sail', 'marry', 'burn', 'bury', 'rule', 'pray', 'bless', 'curse', 'gather',
    'flee', 'spread', 'steal', 'sweep', 'swear', 'teach', 'weep', 'bleed', 'blow', 'choose',
    'dig', 'drive', 'feed', 'forget', 'forgive', 'freeze', 'hang', 'lay', 'lend', 'light',
    'seek', 'shrink', 'sting', 'stink', 'strive', 'swell', 'bend', 'bind', 'bite', 'breed',
    'cling', 'creep', 'deal', 'dwell', 'fling', 'grind', 'kneel', 'leap', 'mourn', 'beg',
  ];
  const POS_IRREGULAR = {
    went: 'go', gone: 'go', got: 'get', gotten: 'get', made: 'make', took: 'take', taken: 'take',
    came: 'come', saw: 'see', seen: 'see', knew: 'know', known: 'know', thought: 'think',
    gave: 'give', given: 'give', found: 'find', told: 'tell', felt: 'feel', left: 'leave',
    kept: 'keep', began: 'begin', begun: 'begin', heard: 'hear', ran: 'run', held: 'hold',
    brought: 'bring', wrote: 'write', written: 'write', sat: 'sit', stood: 'stand', lost: 'lose',
    paid: 'pay', met: 'meet', led: 'lead', understood: 'understand', spoke: 'speak',
    spoken: 'speak', spent: 'spend', grew: 'grow', grown: 'grow', won: 'win', bought: 'buy',
    sent: 'send', built: 'build', fell: 'fall', fallen: 'fall', meant: 'mean', became: 'become',
    said: 'say', slept: 'sleep', woke: 'wake', woken: 'wake', rose: 'rise', risen: 'rise',
    rode: 'ride', ridden: 'ride', flew: 'fly', flown: 'fly', swam: 'swim', threw: 'throw',
    thrown: 'throw', caught: 'catch', drew: 'draw', drawn: 'draw', drank: 'drink', drunk: 'drink',
    ate: 'eat', eaten: 'eat', fought: 'fight', hid: 'hide', hidden: 'hide', knelt: 'kneel',
    lay: 'lie', lain: 'lie', shook: 'shake', shaken: 'shake', shone: 'shine', shot: 'shoot',
    sang: 'sing', sung: 'sing', sank: 'sink', sunk: 'sink', struck: 'strike', swung: 'swing',
    tore: 'tear', torn: 'tear', wore: 'wear', worn: 'wear', fled: 'flee', stole: 'steal',
    stolen: 'steal', swept: 'sweep', swore: 'swear', sworn: 'swear', taught: 'teach',
    wept: 'weep', bled: 'bleed', blew: 'blow', blown: 'blow', chose: 'choose', chosen: 'choose',
    dug: 'dig', drove: 'drive', driven: 'drive', fed: 'feed', forgot: 'forget',
    forgotten: 'forget', forgave: 'forgive', froze: 'freeze', frozen: 'freeze', hung: 'hang',
    laid: 'lay', lent: 'lend', lit: 'light', sought: 'seek', shrank: 'shrink', stung: 'sting',
    bent: 'bend', bound: 'bind', bit: 'bite', bitten: 'bite', bred: 'breed', clung: 'cling',
    crept: 'creep', dealt: 'deal', dwelt: 'dwell', flung: 'fling', ground: 'grind',
    leapt: 'leap', broke: 'break', broken: 'break',
  };
  const POS_VERB_FORMS = new Set(Object.keys(POS_IRREGULAR));
  for (const base of POS_VERBS) for (const form of inflections(base)) POS_VERB_FORMS.add(form);
  const POS_ADJECTIVES = new Set([
    'good', 'bad', 'new', 'old', 'young', 'great', 'small', 'large', 'big', 'little', 'long',
    'short', 'high', 'low', 'tall', 'wide', 'narrow', 'deep', 'shallow', 'thick', 'thin',
    'heavy', 'light', 'dark', 'bright', 'pale', 'black', 'white', 'red', 'green', 'blue',
    'grey', 'gray', 'brown', 'yellow', 'golden', 'silver', 'cold', 'warm', 'hot', 'cool',
    'wet', 'dry', 'soft', 'hard', 'rough', 'smooth', 'sharp', 'dull', 'quiet', 'loud', 'silent',
    'still', 'calm', 'wild', 'fierce', 'gentle', 'kind', 'cruel', 'brave', 'bold', 'proud',
    'strong', 'weak', 'tired', 'weary', 'sick', 'ill', 'dead', 'alive', 'full', 'empty',
    'rich', 'poor', 'free', 'true', 'false', 'real', 'right', 'wrong', 'strange', 'odd',
    'common', 'rare', 'ancient', 'distant', 'near', 'far', 'close', 'open', 'shut', 'broad',
    'fine', 'fair', 'clear', 'clean', 'dirty', 'sweet', 'bitter', 'sour', 'salt', 'fresh',
    'rotten', 'sure', 'certain', 'ready', 'able', 'afraid', 'alone', 'awake', 'aware', 'glad',
    'sad', 'happy', 'angry', 'lonely', 'lovely', 'ugly', 'beautiful', 'pretty', 'grim',
    'stern', 'thick', 'vast', 'huge', 'tiny', 'sudden', 'slow', 'quick', 'swift', 'fast',
    'late', 'early', 'last', 'first', 'next', 'whole', 'entire', 'main', 'only', 'final',
    'hollow', 'narrow', 'steep', 'flat', 'round', 'square', 'crooked', 'straight', 'bare',
    'naked', 'dusty', 'muddy', 'foggy', 'misty', 'stony', 'rocky', 'sandy', 'grassy', 'icy',
    'holy', 'sacred', 'royal', 'noble', 'humble', 'wise', 'foolish', 'clever', 'mad', 'sane',
    'eager', 'keen', 'grave', 'solemn', 'dim', 'faint', 'vivid', 'scarlet', 'crimson', 'amber',
  ]);
  const POS_NOUN_END = /(?:ness|ment|tion|sion|ity|ship|hood|ism|ist|ance|ence|dom|ery|ure|age|ude)s?$/;
  const POS_ADJ_END = /(?:ous|ful|less|able|ible|ical|ic|ive|ish|ary|ian|ent|ant|al|y)$/;
  const POS_VERB_END = /(?:ize|ise|ify|ate)(?:s|d)?$|(?:ized|ised|ified|ated|izing|ising|ifying|ating)$/;
  const POS_Y_NOUNS = new Set(['day', 'way', 'boy', 'key', 'sky', 'city', 'army', 'body', 'story',
    'country', 'party', 'family', 'enemy', 'journey', 'valley', 'army', 'glory', 'memory', 'mercy',
    'history', 'victory', 'century', 'company', 'energy', 'copy', 'lady', 'baby', 'duty', 'pity',
    'jury', 'ivy', 'navy', 'bay', 'clay', 'grey', 'prey', 'toy', 'joy', 'eye', 'money', 'honey',
    'monkey', 'turkey', 'abbey', 'alley', 'chimney', 'trolley', 'study', 'entry', 'library',
    'quarry', 'ferry', 'cherry', 'berry', 'pony', 'colony', 'harmony', 'ceremony', 'testimony']);

  /* One of 'noun', 'verb', 'adjective', 'adverb' or '' for each word of a
     paragraph's `words` (analyzeParagraph). `text` is the paragraph, so a
     capital after a sentence start is not read as a name. */
  function partsOfSpeech(words, text = '') {
    const lower = words.map(word => word.text.toLowerCase());
    const tags = new Array(words.length).fill('');
    const sentenceStart = index => {
      if (index === 0) return true;
      const gap = text.slice(words[index - 1].to, words[index].from);
      return /[.!?…:;"“”]/.test(gap);
    };
    for (let i = 0; i < words.length; i += 1) {
      const word = lower[i];
      const prev = i > 0 && !sentenceStart(i) ? lower[i - 1] : '';
      const next = i + 1 < words.length ? lower[i + 1] : '';
      const original = words[i].text;
      if (/^\p{N}/u.test(original)) continue;
      if (isAdverb(word) || POS_ADVERBS.has(word)) { tags[i] = 'adverb'; continue; }
      if (POS_CLOSED.has(word) || POS_HAVE_BE.has(word) || POS_VERB_TRIGGERS.has(word)) continue;
      const base = word.replace(/['’]s$/u, '');
      // A capital away from a sentence start is a name.
      if (isUpper(original[0]) && !sentenceStart(i) && original !== 'I') { tags[i] = 'noun'; continue; }
      const afterDeterminer = POS_DETERMINERS.has(prev) || POS_PREPOSITIONS.has(prev) || /['’]s$/u.test(lower[i - 1] || '');
      const knownVerb = POS_VERB_FORMS.has(base);
      const knownAdjective = POS_ADJECTIVES.has(base);
      // The word after, when no punctuation stands between: "the cold, wet
      // wind" still describes, "the cold. Wind" does not.
      const joined = Boolean(next) && !/[,;:.!?…"“”()—–]/.test(text.slice(words[i].to, words[i + 1].from));
      const nextIsContent = joined && !POS_CLOSED.has(next) && !POS_HAVE_BE.has(next)
        && !POS_VERB_TRIGGERS.has(next) && !isAdverb(next);
      // A content word after this one that names a thing rather than an act.
      // "the lovely, silly dog": a comma between two describing words.
      const listed = Boolean(next) && /^\s*,\s*$/.test(text.slice(words[i].to, words[i + 1].from))
        && (POS_ADJECTIVES.has(next) || POS_ADJ_END.test(next));
      const nextLooksNoun = listed || (nextIsContent && (!POS_VERB_FORMS.has(next) || POS_ADJECTIVES.has(next)));
      if (POS_VERB_TRIGGERS.has(prev) || (POS_SUBJECTS.has(prev) && knownVerb)) { tags[i] = 'verb'; continue; }
      if (POS_HAVE_BE.has(prev)) {
        if (knownAdjective || POS_ADJ_END.test(base) && !/(?:ed|ing)$/.test(base)) { tags[i] = 'adjective'; continue; }
        if (/(?:ed|ing|en)$/.test(base) || knownVerb) { tags[i] = 'verb'; continue; }
      }
      if (knownAdjective && (afterDeterminer || nextIsContent || !knownVerb)) {
        // "the cold" is a thing; "the cold wind" describes one.
        tags[i] = afterDeterminer && !nextLooksNoun ? 'noun' : 'adjective';
        continue;
      }
      if (afterDeterminer) {
        // "the old road": a describing word before the noun it describes.
        const participle = /(?:ed|ing)$/.test(base) || Object.hasOwn(POS_IRREGULAR, base);
        if (nextLooksNoun && (POS_ADJ_END.test(base) || participle) && !POS_NOUN_END.test(base) && !POS_Y_NOUNS.has(base)) { tags[i] = 'adjective'; continue; }
        tags[i] = 'noun';
        continue;
      }
      if (knownVerb || POS_VERB_END.test(base)) { tags[i] = 'verb'; continue; }
      if (/(?:ed)$/.test(base) && base.length > 4) { tags[i] = 'verb'; continue; }
      if (/ing$/.test(base) && !ING_WORDS.has(base)) { tags[i] = 'verb'; continue; }
      if (POS_NOUN_END.test(base) || POS_Y_NOUNS.has(base)) { tags[i] = 'noun'; continue; }
      if (POS_ADJ_END.test(base) && base.length > 4 && nextIsContent) { tags[i] = 'adjective'; continue; }
      tags[i] = 'noun';
    }
    return tags;
  }

  function reportMarkdown(title, tables) {
    const parts = [`# ${title}`, ''];
    for (const [name, rows] of Object.entries(tables)) {
      parts.push(`## ${name}`, '', markdownTable(rows), '');
    }
    return parts.join('\n');
  }

  return Object.freeze({
    plainBlocks, plainText, stripInlineMarkup, wordCount, suggestedWordCount, wordChars,
    sentenceSpans, dialogueSpans, detectDialogueStyle, analyzeParagraph, analyze, merge, summarize,
    lemmaGroups, stem, isAdverb, adverbLanguage, partsOfSpeech, inflections, wordUsage, wordUsageRows,
    reportTables, reportMarkdown, csv, markdownTable,
    TIERS, STOP_WORDS, TAG_FORMS, FILTER_WORDS, WORD_RE,
  });
}));
