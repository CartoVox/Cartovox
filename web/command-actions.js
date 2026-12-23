/* The command palette's long lists (atlas-command.js): its actions, the
   app preferences it sets in place, the manual's sections and every
   labelled control in the workspaces. They load with the palette's first
   opening, not with the Library; until then, or when they cannot load, the
   palette still reaches every section, world, map view and tool.

   Each list is made from the palette's own helpers (``context``), so a
   command dispatches to controls that already exist, as the palette's do. */
(function (root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCommandActions = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* App preferences the palette changes in place, each as its settings row
     reads: [legend, record section, field, value, option]. The words are the
     dialog's own, so the catalogue already says them in every language. */
  const PREFERENCE_CHOICES = Object.freeze([
    ['Theme', 'appearance', 'theme', 'atlas-dark', 'Atlas Dark'],
    ['Theme', 'appearance', 'theme', 'atlas-light', 'Atlas Day'],
    ['Theme', 'appearance', 'theme', 'cartovox-dark', 'Delta Dark'],
    ['Theme', 'appearance', 'theme', 'parchment-light', 'Delta Light'],
    ['Theme', 'appearance', 'theme', 'abyssal-cartographer', 'Abyssal Cartographer'],
    ['Theme', 'appearance', 'theme', 'ember-forge', 'Ember Forge'],
    ['Theme', 'appearance', 'theme', 'sage-observatory', 'Sage Observatory'],
    ['Theme', 'appearance', 'theme', 'system', 'Follow system'],
    ['Interface density', 'appearance', 'density', 'comfortable', 'Comfortable'],
    ['Interface density', 'appearance', 'density', 'compact', 'Compact'],
    ['Display units', 'appearance', 'units', 'metric', 'Metric'],
    ['Display units', 'appearance', 'units', 'imperial', 'Imperial'],
    ['Explanations', 'appearance', 'explanations', 'folded', 'On hover'],
    ['Explanations', 'appearance', 'explanations', 'always', 'Always show'],
    ['Text size', 'appearance', 'textScale', 1, '100%'],
    ['Text size', 'appearance', 'textScale', 1.1, '110%'],
    ['Text size', 'appearance', 'textScale', 1.25, '125%'],
    ['Motion', 'appearance', 'motion', 'system', 'Follow system'],
    ['Motion', 'appearance', 'motion', 'reduced', 'Reduced'],
    ['Tools shown', 'workspace', 'surface', 'essentials', 'Essentials'],
    ['Tools shown', 'workspace', 'surface', 'everything', 'Everything'],
    ['Workspace focus', 'workspace', 'focus', 'everything', 'Everything'],
    ['Workspace focus', 'workspace', 'focus', 'novelist', 'Novelist'],
    ['Workspace focus', 'workspace', 'focus', 'gm', 'Game master'],
    ['Workspace focus', 'workspace', 'focus', 'cartographer', 'Cartographer'],
    ['Workspace focus', 'workspace', 'focus', 'worldbuilder', 'Worldbuilder'],
  ]);

  /* What else a focus answers to in the palette: "writer" finds Novelist,
     "dm" Game master. */
  const FOCUS_WORDS = Object.freeze({
    everything: 'all tools no focus role',
    novelist: 'writer author book novel role mode',
    gm: 'dm dungeon master gamemaster tabletop ttrpg campaign role mode',
    cartographer: 'map maker mapmaker artist role mode',
    worldbuilder: 'world builder hobbyist planet simulation role mode',
  });

  /* Named for the version its cards are written for (first-run-tour.js),
     said in the reader's language and found by its words in either. */
  function whatsNewCommand({ doc, uiText }) {
    const version = globalThis.CartoVoxFirstRunTour?.WHATS_NEW_EDITION || '';
    const label = version ? uiText('What’s new in {version}', { version }) : uiText('What’s new');
    return { id: 'act:whats-new', group: 'Action', label, said: label,
      hint: 'The features this release brings, each with Show me',
      keywords: `whats new release notes changes features update tour ${version}`,
      run: () => doc.querySelector('[data-open-whats-new]')?.click() };
  }

  /* The minute's tour of the workspace focus put first (guided-tutorial.js);
     Help's button starts it. Everything puts nothing first: no command. */
  function focusTourCommands({ doc }) {
    const focus = globalThis.AtlasWorkspaceFocus?.instance?.current?.() || 'everything';
    if (focus === 'everything') return [];
    return [{ id: 'act:focus-tour', group: 'Action', label: 'Tour for my focus',
      hint: 'A minute’s walk through where your kind of work is',
      keywords: `tour walkthrough focus show me round onboarding ${FOCUS_WORDS[focus] || ''}`,
      run: () => doc.querySelector('#manual-modal [data-start-tutorial="focus"]')?.click() }];
  }

  function actionCommands(context) {
    const { doc, win, go, after, click, advanced, revealBrief, showCheat, showMessages, uiText } = context;
    /* A studio whose module loads with the World workspace: the workspace
       is opened, then its module waited for (a few seconds at most). */
    const openWorldStudio = (name, act, tries = 40) => {
      const loaded = globalThis[name]?.instance;
      if (loaded) { act(loaded); return; }
      if (tries === 40) go('studio');
      if (tries > 0) after(() => openWorldStudio(name, act, tries - 1), 100);
    };
    const names = (...keys) => keys.flatMap(key => [key, uiText(key)]);
    const shapes = [
      ['flat', 'Flat world', '[data-open-flat-world]', 'Flat world workshop', 'flat sheet plane'],
      ['torus', 'Doughnut planet', '[data-open-torus]', 'Doughnut planet workshop', 'torus donut doughnut planet'],
      ['ringworld', 'Ringworld', '[data-open-ringworld]', 'Ringworld workshop', 'ring world habitat cylinder'],
      ['planet_ring', 'Planet + ring', '[data-open-planet-ring]', 'Planet + ring workshop', 'planet ring orbital elevator tether habitat'],
      ['disc', 'Disc world', '#home-shapes-menu [data-create-choice="disc"]', 'A disc world', 'disc disk world'],
    ];
    const settingsTab = name => () => doc.getElementById('app-settings-host')?.settingsSurface?.open(name);
    return [
      { id: 'act:generate', group: 'Action', label: 'Generate world', hint: 'Full simulation with the current brief and seed',
        run: () => { go('explorer'); after(() => click('btn-generate-full'), 80); } },
      { id: 'act:preview', group: 'Action', label: 'Preview this seed', hint: 'Approximate map, nothing saved',
        run: () => { go('explorer'); after(() => click('btn-quick-preview'), 80); } },
      { id: 'act:candidates', group: 'Action', label: 'Find 12 strong matches', hint: 'Score seeds against the brief',
        run: () => { go('explorer'); after(() => click('btn-roll-batch'), 80); } },
      { id: 'act:variations', group: 'Action', label: 'Find 24 variations',
        hint: 'Nearby coast and relief choices; needs a chosen world',
        run: () => { go('explorer'); after(() => click('btn-roll-similar'), 80); } },
      { id: 'act:compare', group: 'Action', label: 'Compare candidates', hint: 'Two to six side by side',
        run: () => {
          go('explorer');
          after(() => {
            globalThis.AtlasCreateWorkspaceController?.go?.('candidates');
            click('btn-open-compare');
          }, 80);
        } },
      { id: 'act:empire-builder', group: 'Action', label: 'Grow empires here · Empire Builder',
        hint: 'Open the Empire Builder on the ground around this point.',
        keywords: 'simulate here empire builder capital', needsWorld: true,
        run: async () => {
          await go('studio');
          openWorldStudio('AtlasMapLocationMenu', menu => menu.simulateHere());
        } },
      { id: 'act:nations', group: 'Action', label: 'Describe an empire', hint: 'The realm roster, under Peoples in the World Brief',
        keywords: 'realm roster nations kingdoms add a realm',
        run: () => { go('explorer'); after(() => { const panel = doc.getElementById('nation-brief-panel'); revealBrief(panel); if (panel) panel.open = true; click('btn-add-realm'); }, 80); } },
      { id: 'act:realms', group: 'Action', label: 'Realms & settlements for a new world',
        hint: 'Which realms and towns the next world invents',
        keywords: 'create nations kingdoms civilization civilisation',
        run: () => {
          go('explorer');
          after(() => {
            const panel = doc.getElementById('nation-brief-panel');
            revealBrief(panel);
            if (panel) panel.open = true;
            doc.getElementById('brief-density')?.focus();
          }, 80);
        } },
      /* The open world's realms: the dashboard row (realms-control.js),
         the same control the Sculptor's Realm tool and the Lore editor
         answer to. */
      { id: 'act:world-realms', group: 'Action', label: 'Realms & settlements for this world',
        hint: 'Generated realms, or only the ones you draw',
        aliases: ['Remove generated settlements', uiText('Remove generated settlements'),
          'Keep terrain and use my own peoples and lore', uiText('Keep terrain and use my own peoples and lore')],
        keywords: 'nations kingdoms borders towns civilization civilisation',
        needsWorld: true,
        run: () => win.AtlasEditorBridge?.realms?.reveal() },
      { id: 'act:clear-realms', group: 'Action', label: 'Clear generated realms',
        hint: 'Keeps the towns; draw your own borders',
        keywords: 'nations kingdoms borders civilization civilisation',
        needsWorld: true,
        run: () => { win.AtlasEditorBridge?.realms?.reveal(); win.AtlasEditorBridge?.realms?.clear(); } },
      /* A rename or a rewritten field saved from the map or a page is taken
         back in the Lore editor, which nobody would look for by that name. */
      { id: 'act:undo-canon', group: 'Action', label: 'Undo canon edit',
        hint: uiText('Lore editor'),
        aliases: ['undo', 'undo rename', 'undo last edit', 'undo a change', 'take back an edit', uiText('Undo')],
        needsWorld: true,
        run: async () => {
          await go('dossier');
          after(() => {
            const editor = doc.getElementById('lore-editor'), undo = doc.getElementById('le-undo');
            if (!editor || !undo) return;
            editor.open = true;
            undo.scrollIntoView({ block: 'center' });
            if (undo.disabled) editor.querySelector('summary')?.focus();
            else { undo.focus(); undo.click(); }
          }, 80);
        } },
      /* Roads on a saved world: the Sculptor's Road tool draws one, and
         Realms & settlements switches the generated ones and the sea
         lanes back on for a world built without them. */
      { id: 'act:draw-road', group: 'Action', label: 'Draw a road',
        hint: 'The Sculptor\'s Road tool',
        keywords: 'route path highway track sea lane',
        needsWorld: true,
        run: () => {
          go('studio');
          after(() => {
            if (!doc.getElementById('editor-toolbar')?.open) click('btn-open-sculptor');
            after(() => doc.querySelector('#editor-toolbar .editor-tool-btn[data-tool="road"]')?.click(), 120);
          }, 80);
        } },
      /* A river laid along a line: a new course, a tributary, or a river
         kept where it runs (the Sculptor's River line tool). */
      { id: 'act:draw-river-line', group: 'Action', label: 'Draw a river line',
        hint: 'The Sculptor\'s River line tool',
        keywords: 'river course tributary stream water keep move',
        needsWorld: true,
        run: () => {
          go('studio');
          after(() => {
            if (!doc.getElementById('editor-toolbar')?.open) click('btn-open-sculptor');
            after(() => doc.querySelector('#editor-toolbar .editor-tool-btn[data-tool="river-line"]')?.click(), 120);
          }, 80);
        } },
      { id: 'act:world-roads', group: 'Action', label: 'Roads and sea lanes for this world',
        hint: 'Generated, your own, or none; rebuilds the peoples only',
        keywords: 'sea lanes routes',
        needsWorld: true,
        run: () => win.AtlasEditorBridge?.realms?.reveal() },
      /* The World export menu's handout (map-exports.js showTreasureSetup):
         a map to a hoard on the landmarks overlay or to any named place. */
      { id: 'act:treasure-map', group: 'Action', label: 'Treasure map handout',
        hint: 'A torn map with a trail to an X and clues from the world, for a hoard or any named place',
        keywords: 'treasure map hoard x marks the spot clues players handout',
        needsWorld: true,
        run: () => { go('studio'); after(() => click('btn-dl-treasure-map'), 80); } },
      /* The Export menu's pack for Unity, Unreal Engine and Godot (engine-pack.js). */
      { id: 'act:engine-pack', group: 'Action', label: 'Game engine pack',
        hint: 'A RAW heightmap at an engine\'s size, splatmaps, water and trees, river splines and settlements, with the scale and import steps',
        keywords: 'unity unreal engine godot heightmap raw splatmap terrain game',
        // Named by its engines too: "unity" is the engine before Fantasy
        // Grounds Unity's module.
        aliases: ['Unity, Unreal Engine and Godot terrain'],
        needsWorld: true,
        run: () => { go('studio'); after(() => click('btn-dl-engine-pack'), 80); } },
      { id: 'act:world-tongue', group: 'Action', label: 'Define a tongue for this world',
        hint: 'A language of your own in the open world’s Lexicon',
        keywords: 'create make add new language conlang constructed names',
        needsWorld: true,
        run: () => {
          go('dossier');
          after(() => {
            doc.querySelector('#tab-dossier [data-view="lexicon"]')?.click();
            // The Lexicon reads the world's tongues before it draws its bar.
            let tries = 0;
            const press = () => {
              const button = doc.querySelector('#dossier-content [data-lexicon-action="define"]');
              if (button) button.click();
              else if ((tries += 1) < 100) after(press, 200);
            };
            press();
          }, 80);
        } },
      { id: 'act:tongue', group: 'Action', label: 'Define a tongue', hint: 'Blend real-language sounds into a naming language',
        keywords: 'create make add new language conlang constructed names',
        run: () => { go('explorer'); after(() => click('btn-add-tongue'), 80); } },
      ...shapes.map(([shape, label, selector, workshop, words]) => ({
        id: 'act:workshop-' + shape, group: 'Action', label, feature: true,
        tip: uiText('Set up a {name} world in its creation workshop.', {name: uiText(label)}),
        hint: uiText('World shapes'), aliases: names(workshop), keywords: words + ' workshop create build world shapes',
        run: () => doc.querySelector(selector)?.click(),
      })),
      { id: 'act:brief-vocabulary', group: 'Action',
        tip: uiText('Browse the words CartoVox recognises in your world brief.'), label: 'Words the brief understands', feature: true,
        aliases: names('Story keywords'), keywords: 'brief vocabulary dictionary writing prompts example phrases',
        run: async () => {
          await go('explorer');
          const start = doc.getElementById('create-start');
          if (start && start.getClientRects().length) click('create-start-skip');
          const button = doc.getElementById('btn-brief-vocabulary');
          if (!button) return;
          revealBrief(button);
          if (button.getAttribute('aria-expanded') !== 'true') button.click();
          button.focus();
        } },
      { id: 'act:sky-moons', group: 'Action',
        tip: uiText('Open Sky setup to compare the moons, check their orbits and read their combined tide.'), label: 'Sky setup', feature: true, needsWorld: true,
        aliases: names('Add more moons', 'Additional moons', 'Open Sky setup at its moons'),
        keywords: 'sky setup moons moon orbits stability tides satellites several multiple',
        run: async () => {
          await go('studio');
          doc.dispatchEvent(new win.CustomEvent('cartovox:open-sky', {detail: {section: 'moons'}}));
        } },
      { id: 'act:thesis', group: 'Action', label: 'Write what the world is about', hint: 'The thesis in the World Brief',
        run: () => { go('explorer'); after(() => { revealBrief(doc.getElementById('brief-thesis')); doc.getElementById('brief-thesis')?.focus(); }, 80); } },
      { id: 'act:guide', group: 'Action',
        tip: uiText('Follow the checklist for setting up a world.'), label: 'Open the setup guide',
        run: () => { go('explorer'); after(() => click('btn-open-checklist'), 80); } },
      { id: 'act:path', group: 'Action', label: 'Change how to begin', hint: 'Generate, import, draw, or deep time',
        run: () => { go('explorer'); after(() => click('create-route-change'), 80); } },
      { id: 'act:import', group: 'Action', label: 'Import a map', hint: 'Heightfield or land-and-water image',
        run: () => doc.querySelector('[data-open-import]')?.click() },
      { id: 'act:draw', group: 'Action',
        tip: uiText('Open an empty canvas to draw your world’s geography.'), label: 'Draw a world on the blank canvas',
        run: () => doc.querySelector('[data-open-draw]')?.click() },
      /* Age my world (deep-time-age-world.js): the open globe as a Deep
         Time history's first era, run forward; the World's build record
         has the same door. */
      { id: 'act:age-world', group: 'Action', label: 'Age my world',
        hint: 'Run this world 100 to 400 million years into the future in Deep Time',
        keywords: 'deep time future forward aging age drift plates geology million years',
        needsWorld: true,
        // Through the World's own door (app-shell.js "age-world-deep-time").
        run: () => {
          const door = doc.createElement('button');
          door.type = 'button';
          door.hidden = true;
          door.dataset.uiAction = 'age-world-deep-time';
          doc.body.append(door);
          door.click();
          door.remove();
        } },
      { id: 'act:deep-time', group: 'Action',
        tip: uiText('Run the geological simulation with the selected starting continents.'), label: 'Simulate a Deep Time cycle',
        run: () => { go('history'); after(() => click('btn-run-history'), 80); } },
      { id: 'act:follow-continent', group: 'Action',
        tip: uiText('Track a landmass through the eras of its geological history.'), label: 'Follow a continent', feature: true,
        aliases: names('Track a landmass'), keywords: 'follow track continent drift plate movement across eras',
        run: async () => {
          await go('history');
          const follow = doc.getElementById('history-follow-continent');
          if (follow?.getClientRects().length && !follow.disabled) {
            if (follow.getAttribute('aria-pressed') !== 'true') follow.click();
            follow.focus();
          } else {
            const saved = doc.getElementById('history-saved');
            (saved?.getClientRects().length && !saved.disabled ? saved : doc.getElementById('history-duration'))?.focus();
          }
        } },
      { id: 'act:deep-time-video', group: 'Action',
        tip: uiText('Choose how to record the geological timeline as an animation.'), label: 'Export a Deep Time video or GIF',
        aliases: names('Export playback'), keywords: 'playback export movie film video gif timelapse time-lapse animation share geological history',
        run: async () => {
          await go('history');
          const panel = doc.getElementById('history-animation-export');
          if (!panel) return;
          panel.open = true;
          panel.querySelector('summary')?.focus();
        } },
      { id: 'act:advanced', group: 'Action',
        tip: uiText('Edit the detailed simulation and rendering settings for the next build.'), label: 'Open Advanced world settings',
        run: () => advanced() },
      { id: 'act:recipe-save', group: 'Action',
        tip: uiText('Keep the current creation settings as a named recipe for later worlds.'), label: 'Save the Create sheet as a recipe',
        run: () => { advanced({ group: 'recipes' }); after(() => click('btn-settings-save-recipe'), 80); } },
      { id: 'act:layout', group: 'Action', label: 'Open Layout', hint: 'Panel arrangement and hidden panels',
        run: () => globalThis.atlasLayout?.open?.() },
      { id: 'act:help', group: 'Action',
        tip: uiText('Read the manual and its illustrated introductions to the tools.'), label: 'Open the manual',
        run: () => doc.querySelector('[data-open-manual]')?.click() },
      { id: 'act:tour', group: 'Action',
        tip: uiText('Follow the guided steps for {name}.', {name: uiText('Take the tool tour')}), label: 'Take the tool tour',
        run: () => { doc.querySelector('[data-open-manual]')?.click(); after(() => doc.querySelector('[data-start-capability-tour]')?.click(), 120); } },
      /* The guided tutorials (guided-tutorial.js): the buttons in the
         manual start them, and load the module on the first press. */
      { id: 'act:tutorial', group: 'Action', label: 'Your first world in ten minutes',
        hint: 'A guided tutorial on the real controls',
        keywords: 'tutorial guide learn onboarding beginner start walkthrough',
        run: () => doc.querySelector('[data-start-tutorial="first-world"]')?.click() },
      /* The start screen (title-screen.js), as the rail's logo opens it:
         nothing beneath it closes, and Continue goes back. */
      { id: 'act:start-screen', group: 'Action', label: 'Go to the start screen',
        hint: 'The title screen, with Continue back to this world',
        keywords: 'title screen start menu home main menu splash',
        run: () => doc.querySelector('[data-open-start-screen]')?.click() },
      /* The World map's own layout (ui-layout-editor.js), as F9 starts it. */
      { id: 'act:arrange-workspace', group: 'Action', label: 'Rearrange the workspace',
        hint: 'Move the map\'s task strip, key, view controls and toolbar (F9)',
        keywords: 'layout arrange move rearrange hud toolbar panels customise customize workspace f9',
        needsWorld: true,
        run: async () => {
          if (!globalThis.AtlasWorkspaceLayout) globalThis.switchTab?.('studio');
          for (let wait = 0; wait < 100 && !globalThis.AtlasWorkspaceLayout; wait += 1) {
            await new Promise(resolve => setTimeout(resolve, 50));
          }
          globalThis.AtlasWorkspaceLayout?.start();
        } },
      /* What this version brought (whats-new.js); Help's button opens it. */
      whatsNewCommand(context),
      ...focusTourCommands(context),
      { id: 'act:tutorial-resume', group: 'Action',
        tip: uiText('Return to the last step reached in your tutorial.'), label: 'Resume the tutorial',
        keywords: 'tutorial guide continue',
        run: () => doc.querySelector('[data-start-tutorial="resume"]')?.click() },
      { id: 'act:tutorial-gm', group: 'Action', label: 'Tutorial: for game masters',
        purpose: uiText('Follow the guided steps for {name}.', {name: uiText('Tutorial: for game masters')}),
        keywords: 'tutorial campaign calendar session gm',
        run: () => doc.querySelector('[data-start-tutorial="game-master"]')?.click() },
      { id: 'act:tutorial-novelist', group: 'Action', label: 'Tutorial: for novelists',
        purpose: uiText('Follow the guided steps for {name}.', {name: uiText('Tutorial: for novelists')}),
        keywords: 'tutorial book chapter corkboard writer',
        run: () => doc.querySelector('[data-start-tutorial="novelist"]')?.click() },
      { id: 'act:tutorial-maps', group: 'Action', label: 'Tutorial: for map-makers',
        purpose: uiText('Follow the guided steps for {name}.', {name: uiText('Tutorial: for map-makers')}),
        keywords: 'tutorial render studio print cmyk large map',
        run: () => doc.querySelector('[data-start-tutorial="map-maker"]')?.click() },
      /* Story canvases (story-canvas.js): Play's button opens them. */
      { id: 'act:story-canvas', group: 'Action', label: 'Open the story canvas',
        hint: 'An endless board of clues, characters and map crops tied with red string',
        keywords: 'whiteboard investigation mystery corkboard red string clues plot board canvas',
        run: () => click('campaign-story-canvas') },
      /* The author's own colour ramps, and compass roses and borders
         (colour-ramp-studio.js, compass-designer.js), kept with the world.
         Both load with the World workspace, which is opened first. */
      { id: 'act:colour-ramps', group: 'Action', label: 'Colour ramps',
        hint: 'Your own colour gradients for heights, temperature, rain and any map, kept with this world',
        keywords: 'colour color ramp gradient palette scale stops elevation bathymetry temperature precipitation realm preset',
        needsWorld: true,
        run: () => openWorldStudio('AtlasColourRampStudio', studio => studio.open()) },
      { id: 'act:compass-designer', group: 'Action', label: 'Compass and border designer',
        hint: 'Your own compass roses and borders for Render Studio and atlas plates',
        keywords: 'compass rose wind rose north fleur de lis border frame greek key rope chequer vine furniture',
        needsWorld: true,
        run: () => openWorldStudio('AtlasCompassDesigner', designer => designer.open()) },
      { id: 'act:keys', group: 'Action', label: 'Keyboard shortcuts', hint: 'Press ?',
        tip: uiText('See the keyboard shortcuts available in the app.'),
        run: () => showCheat(true) },
      { id: 'act:messages', group: 'Action', label: 'Messages from this session',
        hint: 'What CartoVox said, newest first',
        keywords: 'notifications notices history toasts log errors',
        run: () => showMessages(true) },
      { id: 'act:import-files', group: 'World', label: 'Import files', needsWorld: true,
        run: async () => {
          await go('studio');
          win.AtlasImportExport?.open({mode: 'import'});
        } },
      { id: 'act:find-setting', group: 'Settings', label: 'Find setting',
        run: async () => {
          await settingsTab('appearance')();
          doc.getElementById('app-settings-find')?.focus();
        } },
      { id: 'act:find-chapter', group: 'Write', label: 'Find in chapter', needsWorld: true,
        run: async () => {
          await go('manuscript');
          doc.querySelector('[data-side-tab="search"]')?.click();
          doc.getElementById('manuscript-replace-find')?.focus();
        } },
      { id: 'set:editing', group: 'Settings', label: 'Editing & recovery', run: settingsTab('editing') },
      { id: 'set:appearance', group: 'Settings', label: 'Appearance', hint: 'Theme', run: settingsTab('appearance') },
      { id: 'set:accessibility', group: 'Settings', label: 'Accessibility', run: settingsTab('accessibility') },
      { id: 'set:workspace', group: 'Settings', label: 'Workspace & layout', run: settingsTab('workspace') },
      { id: 'set:creation', group: 'Settings', label: 'Creation defaults', run: settingsTab('creation') },
      { id: 'set:performance', group: 'Settings', label: 'Performance', run: settingsTab('performance') },
      { id: 'set:data', group: 'Settings', label: 'Data & privacy',
        keywords: 'privacy data storage folder', run: settingsTab('data') },
      { id: 'set:updates', group: 'Settings', label: 'Updates & support',
        aliases: ['Check for updates', uiText('Check for updates')], run: settingsTab('updates') },
      { id: 'set:releases', group: 'Settings', label: 'Release notes', run: settingsTab('releases') },
      { id: 'go:library', group: 'Go to', label: 'Library · World Library',
        hint: 'Saved worlds and recoverable trash',
        tip: 'Open the Library and show your saved worlds.', run: () => go('archive') },
    ];
  }

  /* Each app preference as a command that sets it straight away, without
     the dialog: "compact", "imperial" or "ember" is one Enter from done.
     The one already in force says so instead of offering itself. */
  function preferenceCommands(context) {
    const { doc, win, uiText } = context;
    const settings = win.atlasAppSettings;
    if (!settings?.get || !settings?.set) return [];
    const now = settings.get();
    const pairs = Object.entries(win.AtlasAppSettings?.WORKSPACE_FOCUS_PAIRS || {}).map(([key, label]) =>
      ['Workspace focus', 'workspace', 'focus', key, label]);
    return [...PREFERENCE_CHOICES, ...pairs].map(([legend, section, field, value, option]) => {
      const symbols = field === 'units' && win.AtlasUnits
        ? ['distance-km', 'length-m', 'temperature-c'].map(kind => win.AtlasUnits.unit(kind, value)).join(', ')
        : '';
      const caption = symbols ? `${option} · ${symbols}` : option;
      const label = `${uiText(legend)}: ${uiText(caption)}`;
      const current = now?.[section]?.[field] === value;
      return {
        id: `pref:${section}.${field}=${value}`, group: 'Settings', label,
        tip: uiText('Set {setting} to {option} on this computer.', {setting: uiText(legend), option: uiText(caption)}),
        hint: current ? uiText('In use') : uiText('App settings'),
        keywords: `${legend} ${caption} preference app settings ${field === 'focus' ? value.split('+').map(id => FOCUS_WORDS[id] || '').join(' ')
          : field === 'theme' && /dark/.test(value) ? 'dark mode night'
            : field === 'theme' && /light/.test(value) ? 'light mode day' : ''}`,
        run: () => {
          if (current) return;
          settings.set({ [section]: { [field]: value } });
          win.AtlasInteractionState?.notify?.(doc, { kind: 'completed', title: label });
        },
      };
    });
  }

  /* The manual's sections, each opened at its heading: "rivers" or
     "support" finds the page that explains it, not only the tool. */
  function manualCommands(context) {
    const { doc, win, after, uiText, plainCaption } = context;
    return Array.from(doc.querySelectorAll('#manual-modal :is(.manual-section, .manual-limits) > h3'))
      .map((heading, index) => ({
        id: `manual:${index}`, group: 'Manual',
        label: plainCaption(heading),
        tip: uiText('Read the manual section on {name}.', {name: plainCaption(heading)}),
        hint: uiText('In the manual'),
        keywords: plainCaption(heading.parentElement).slice(0, 600),
        run: () => {
          doc.querySelector('[data-open-manual]')?.click();
          after(() => {
            heading.scrollIntoView({ block: 'start', behavior: 'auto' });
            heading.classList.add('route-highlight');
            win.setTimeout(() => heading.classList.remove('route-highlight'), 1600);
          }, 120);
        },
      }))
      .filter(cmd => cmd.label);
  }

  /* Every way out of the World map's Export menu, by its own title and its
     formats: "export pdf" finds the bound atlas, the vector map and the
     large map. The treasure map and the engine pack are actions already. */
  const EXPORTS_AS_ACTIONS = Object.freeze(['btn-dl-treasure-map', 'btn-dl-engine-pack']);
  function exportCommands(context) {
    const { doc, go, after, click, uiText, plainCaption } = context;
    const menu = doc.getElementById('export-dropdown-menu');
    if (!menu) return [];
    const out = [];
    // `onlyByName`: a folded chip, found only by its own name.
    const add = (control, title, formats, onlyByName) => {
      if (!control.id || EXPORTS_AS_ACTIONS.includes(control.id) || control.classList.contains('hidden')) return;
      out.push({
        id: `export:${control.id}`, group: 'Export', label: title,
        tip: context.purposeOf?.(control) || context.purposeOf?.(control.closest('.export-item')),
        hint: [uiText('World · Map'), uiText('Export'), formats].filter(Boolean).join(' · '),
        keywords: `export download save picture image map ${formats.replace(/·/g, ' ')}`,
        aliases: [`${title} ${formats.replace(/·/g, ' ')}`, ...(context.aliases?.(`export:${control.id}`) || [])],
        needsWorld: true,
        ...(onlyByName ? { onlyByName } : {}),
        run: () => { go('studio'); after(() => click(control.id), 80); },
      });
    };
    menu.querySelectorAll('.export-item').forEach(item => {
      const titleNode = item.querySelector('.export-item-title');
      const badge = item.querySelector('.export-badge');
      const title = titleNode ? plainCaption(titleNode) : '';
      const formats = badge ? plainCaption(badge) : '';
      if (!title) return;
      if (item.classList.contains('export-chooser')) {
        const chips = [...item.querySelectorAll('.export-chip[id]:not(.export-toggle)')]
          .filter(chip => !chip.classList.contains('hidden'));
        // A chooser's chips are its exports: "Terrain surface: STL".
        if (!item.dataset.commandFold) {
          chips.forEach(chip => add(chip, `${title}: ${plainCaption(chip)}`, formats));
          return;
        }
        /* A long chooser is one result, "Current map in another projection…",
           that opens the menu at its chips: "export" listed nine near-identical
           projection rows first (re-audit 2, #17). Each chip still answers to
           its own name: "robinson" finds the Robinson PNG. */
        const names = chips.map(chip => plainCaption(chip));
        out.push({
          id: `export:${item.dataset.commandFold}`, group: 'Export',
          label: uiText('Current map in another projection…'),
          tip: uiText('Choose the projection for the map image you want to export.'),
          hint: [uiText('World · Map'), uiText('Export'), formats].filter(Boolean).join(' · '),
          keywords: `export download save projection ${formats.replace(/·/g, ' ')} ${names.join(' ')}`,
          aliases: [uiText('Export in a projection'), title],
          needsWorld: true,
          run: () => {
            go('studio');
            after(() => {
              if (doc.getElementById('export-dropdown-menu')?.classList.contains('hidden')) click('btn-export-dropdown');
              after(() => {
                const all = doc.getElementById('export-all-formats');
                if (all && !all.open) all.open = true;
                item.scrollIntoView?.({ block: 'nearest' });
                chips[0]?.focus?.();
              }, 60);
            }, 80);
          },
        });
        chips.forEach((chip, index) => add(chip, `${title}: ${names[index]}`, formats, [names[index]]));
      } else {
        add(item, title, formats);
      }
    });
    // A continent or region map's own Export items (continent-maps.js),
    // Explore in 3D among them, while one is open.
    if (doc.body?.classList.contains('continent-map-open')) {
      doc.querySelectorAll('#continent-export-items [data-continent-export]').forEach(button => {
        const kind = button.dataset.continentExport;
        const title = plainCaption(button);
        if (kind === 'world' || button.hidden || !title) return;
        out.push({
          id: `export:continent-${kind}`, group: 'Export', label: title, tip: context.purposeOf?.(button),
          hint: [uiText('Export this map')].join(' · '),
          keywords: `export download save ${title}`, needsWorld: true,
          // The menu listens on itself, so the item's own click is enough.
          run: () => { go('studio'); after(() => button.click(), 80); },
        });
      });
    }
    return out;
  }

  /* The World map's Tools menu, the Compendium's sections and studios, and
     every studio or sheet a workspace opens with a `btn-open-…` button (or
     an `…-open` button that names the panel it opens), read from the page
     as it is when the palette opens: a tool added to any of them is found
     by its own caption with no change here (UI audit 4.3). A control the
     Essentials depth hides, a hidden one or a disabled one is not offered;
     the Tools menu's tools that MAP_TOOLS already names keep their key. */
  function menuCommands(context) {
    const { doc, go, after, click, g, uiText, plainCaption, WORKSPACES, TAB_LABELS, TAB_OF_SECTION,
      MAP_TOOL_IDS = [] } = context;
    const essentials = doc.getElementById('app')?.dataset.surface === 'essentials';
    const known = new Set(MAP_TOOL_IDS);
    const out = [];
    const offered = control => Boolean(control.id) && !known.has(control.id)
      && !control.disabled && control.getAttribute('aria-disabled') !== 'true'
      && !control.classList.contains('hidden') && !control.closest('[hidden]')
      && !(essentials && control.closest('[data-depth="advanced"]'));
    const purpose = control => control.getAttribute('data-key-base') || control.getAttribute('data-tip')
      || control.getAttribute('title') || '';
    // A control's own name: its accessible name, else its first words.
    const nameOf = control => (control.getAttribute('aria-label')
      || plainCaption(control.querySelector(':scope > span, :scope > strong') || control)).trim();
    const heading = group => {
      const id = group?.getAttribute('aria-labelledby');
      const title = id ? doc.getElementById(id) : null;
      return title ? plainCaption(title) : '';
    };
    const add = (control, row) => {
      known.add(control.id);
      out.push({ purpose: purpose(control), feature: true, ...row });
    };

    doc.querySelectorAll('#map-tools-menu .world-task-action[id]').forEach(button => {
      if (!offered(button)) return;
      const label = nameOf(button);
      if (!label) return;
      add(button, {
        id: `menu:${button.id}`, group: 'Map tool', label,
        tip: purpose(button) || uiText('Open {name} on the World map.', {name: label}),
        hint: [uiText('World · Map'), uiText('Tools'), heading(button.closest('[role="group"]'))]
          .filter(Boolean).join(' · '),
        needsWorld: true,
        run: () => { go('studio'); after(() => click(button.id), 80); },
      });
    });

    doc.querySelectorAll('#codex-category-list :is(.codex-nav-link[data-view], .codex-authoring-link[id])')
      .forEach(link => {
        // A text filter in the Compendium only narrows its sidebar. The
        // palette still offers the whole index at the chosen tool depth.
        const hidden = link.closest('[hidden]');
        const filtered = doc.getElementById('compendium-section-search')?.value.trim();
        if ((hidden && !(filtered && hidden.matches('li, .codex-nav-group')))
            || (essentials && link.closest('[data-depth="advanced"]'))) return;
        const label = plainCaption(link);
        if (!label) return;
        const key = link.id || `view:${link.dataset.view}`;
        if (known.has(key)) return;
        known.add(key);
        out.push({
          id: `compendium:${key}`, group: 'Compendium', label,
          previousId: link.dataset.loreStructured ? `lore:${link.dataset.loreStructured}`
            : link.dataset.loreSection ? `ctl:${link.dataset.loreSection}` : null,
          hint: [uiText('Write'), uiText('Compendium'), heading(link.closest('.codex-nav-group'))]
            .filter(Boolean).join(' · '),
          purpose: purpose(link), keywords: link.getAttribute('data-search') || '',
          feature: true, needsWorld: true,
          run: async () => {
            await go('dossier');
            link.click();
          },
        });
      });

    doc.querySelectorAll('.tab-view :is(button[id^="btn-open-"], button[id$="-open"][aria-controls])')
      .forEach(button => {
        if (!offered(button) || button.closest('#map-tools-menu, #export-dropdown-menu, #codex-category-list')) return;
        const section = button.closest('.tab-view');
        const tab = section ? TAB_OF_SECTION[section.id] : null;
        const label = nameOf(button);
        // A long caption is a card, not a studio's name.
        if (!tab || !label || label.length > 48) return;
        const workspace = WORKSPACES[doc.querySelector(`.tab-btn[data-tab="${tab}"]`)?.dataset.workspace] || '';
        add(button, {
          id: `open:${button.id}`, group: 'Studio', label,
          tip: purpose(button) || uiText('Open {name} in the {workspace} workspace.', {name: label, workspace: uiText(workspace || TAB_LABELS[tab] || tab)}),
          hint: [workspace, TAB_LABELS[tab] || tab].filter(Boolean).map(part => uiText(part)).join(' · '),
          run: () => {
            go(tab);
            after(() => {
              g('revealControl')?.(button.id);
              click(button.id);
            }, 80);
          },
        });
      });
    return out;
  }

  /* What none of those menus holds: the planet's rings and
     second star in Create, and the map's central meridian in Map
     appearance. */
  function extraCommands(context) {
    const { doc, go, after, click, advanced, uiText } = context;
    const meridian = (id, label, tip, keywords, act) => ({
      id: `view:${id}`, group: 'Map tool', label, tip: uiText(tip),
      hint: [uiText('World · Map'), uiText('Map appearance')].join(' · '),
      keywords, feature: true, needsWorld: true,
      run: () => {
        go('studio');
        after(() => {
          const menu = doc.getElementById('map-view-menu');
          if (menu && !menu.open) menu.open = true;
          after(() => act(doc.getElementById(id)), 60);
        }, 80);
      },
    });
    return [
      { id: 'planet:rings', group: 'Control', label: 'Rings',
        tip: uiText('Open the controls for adding rings to this planet.'), hint: [uiText('Create'), uiText('Planet')].join(' · '),
        keywords: 'planetary rings ring shadow ringed planet', feature: true,
        run: () => advanced({ setting: 'rings_enabled' }) },
      { id: 'planet:second-star', group: 'Control', label: 'Second star',
        tip: uiText('Open the star system settings to add or change the companion star.'), hint: [uiText('Create'), uiText('Planet')].join(' · '),
        keywords: 'two suns binary stars double star companion star twin suns', feature: true,
        run: () => advanced({ setting: 'star_system' }) },
      meridian('map-name-style', 'Map names', 'Choose the lettering style for place names on this map.', 'text size font labels outline halo map lettering type size',
        control => { if (control) { control.open = true; control.querySelector('summary')?.focus(); } }),
      { id: 'view:hex-width', group: 'Map tool', label: 'Hex width', feature: true, needsWorld: true,
        hint: uiText('Open a continent or region to set its hex width.'),
        aliases: ['Hex size', uiText('Hex size')], keywords: 'hex grid width spacing miles kilometres kilometers',
        run: async () => {
          await go('studio');
          doc.defaultView?.AtlasContinentMaps?.instance?.openHexWidth();
        } },
      { id: 'view:hex-grid', group: 'Map tool', label: 'Hex grid', tip: uiText('Draw a hex grid over the current map.'),
        hint: uiText('Map appearance'), keywords: 'hex hexes hexcrawl hex map',
        feature: true, needsWorld: true,
        run: () => {
          const viewer = doc.defaultView;
          const closer = viewer?.AtlasContinentMaps?.instance;
          if (closer?.isOpen()) {
            closer.setGridMode('hex');
            return;
          }
          go('studio');
          after(() => viewer?.AtlasMapExtras?.instance?.setGrid('hex'), 80);
        } },
      meridian('map-meridian-range', 'Central meridian', 'Adjust the central longitude to move the map’s seam.', 'meridian turn the world wrap cut seam longitude',
        control => control?.focus?.()),
      meridian('map-meridian-ocean', 'Centre on ocean', 'Place the map seam over the ocean to keep more land together.', 'center on ocean meridian seam keep continent whole',
        control => control?.click?.()),
    ];
  }

  /* Every labelled control in the workspaces, reached by revealing it. */
  function controlCommands(context) {
    const { doc, go, after, g, uiText, plainCaption, WORKSPACES, TAB_LABELS, TAB_OF_SECTION } = context;
    const out = [];
    const seen = new Set([...doc.querySelectorAll('#codex-category-list [data-lore-section]')]
      .map(door => door.dataset.loreSection));
    doc.querySelectorAll('.tab-view label, .tab-view details > summary').forEach(node => {
      const section = node.closest('.tab-view');
      const tab = section ? TAB_OF_SECTION[section.id] : null;
      if (!tab) return;
      let control = null;
      let caption = '';
      if (node.tagName === 'SUMMARY') {
        const details = node.parentElement;
        if (!details.id) return;
        control = details;
        caption = plainCaption(node.querySelector('strong, h3, h2') || node);
      } else {
        control = node.querySelector('select, input:not([type=hidden]), textarea') || null;
        if (!control || !control.id) return;
        const span = node.querySelector(':scope > span, :scope > strong, :scope > .field-label');
        caption = plainCaption(span || node);
      }
      if (!caption || caption.length > 60 || seen.has(control.id)) return;
      seen.add(control.id);
      const workspace = WORKSPACES[doc.querySelector(`.tab-btn[data-tab="${tab}"]`)?.dataset.workspace] || '';
      out.push({
        id: `ctl:${control.id}`, group: 'Control',
        label: caption,
        tip: uiText('Reveal {name} in {section} and move focus there.', {name: caption, section: uiText(TAB_LABELS[tab] || tab)}),
        hint: [workspace, TAB_LABELS[tab] || tab].filter(Boolean).join(' · '),
        run: () => {
          go(tab);
          const target = control;
          after(() => {
            /* The start chooser hides the whole sheet; step past it. */
            const chooser = doc.getElementById('create-start');
            if (tab === 'explorer' && chooser && !chooser.classList.contains('hidden')
                && !chooser.contains(target)) {
              doc.getElementById('create-start-skip')?.click();
            }
            /* A collapsed group hides its controls behind a handle. */
            const collapsed = target.closest('.is-panel-collapsed');
            collapsed?.querySelector('.panel-collapse-toggle')?.click();
            const section = target.closest('#lore-editor .le-group');
            section?.dispatchEvent(new CustomEvent('atlas:lore-section-request', { bubbles: true }));
            g('revealControl')?.(target.id);
            if (target.tagName === 'DETAILS') target.open = true;
            after(() => target.focus?.({ preventScroll: true }), 260);
          }, 60);
        },
      });
    });
    return out;
  }

  return { PREFERENCE_CHOICES, actionCommands, preferenceCommands, manualCommands, controlCommands,
    exportCommands, menuCommands, extraCommands };
}));
