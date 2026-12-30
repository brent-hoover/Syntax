function sequencer() {
    return {
        // State
        ws: null,
        patterns: {},
        bpm: 120,
        playing: false,
        currentStep: -1,
        log: [],
        commandInput: '',
        aiInput: '',
        aiLoading: false,
        activeTab: 'command',
        aiLog: [],
        selectedPattern: null,
        collapsedPatterns: {},
        scrollIndex: 0,
        showHelp: false,
        showQuickStart: false,
        showMidi: false,
        showExplain: false,
        explainLines: [],
        explainPage: 0,
        explainPageSize: 20,
        macroEditor: { open: false, name: '', commands: '', params: [] },
        octaveOffset: 0, // 0=Element, -1=Yamaha, -2=Ableton
        drumMap: {}, // {midi_note: name} from server
        midiLog: [], // scrolling text MIDI output
        midiLogMax: 200,
        _pendingMidiNotes: [], // accumulator for current step
        tracks: {},
        activeView: 'pattern',
        rackTrack: null,
        rackSound: null,
        arrangement: {
            clips: {},
            measure_steps: 16,
            loop_start: null,
            loop_end: null,
        },
        clipsByTrack: {},
        hiddenArrangerTracks: [], // names, set by 'hide <track>' in arranger view
        song_mode: false,
        selectedClip: null,
        arrangerScrollLeft: 0,
        barWidth: 80,
        layoutWidth: localStorage.getItem('layoutWidth') || 'none',
        layoutPresets: [
            { label: 'Compact', value: '960px' },
            { label: 'Normal', value: '1200px' },
            { label: 'Wide', value: '1600px' },
            { label: 'Full', value: 'none' },
        ],

        // Command history
        commandHistory: JSON.parse(localStorage.getItem('commandHistory') || '[]'),
        historyIndex: -1,

        // Lifecycle
        init() {
            this.log = JSON.parse(localStorage.getItem('log') || '[]');
            this.aiLog = JSON.parse(localStorage.getItem('aiLog') || '[]');
            // Migrate old layoutWidth values
            if (this.layoutWidth === '100%') {
                this.layoutWidth = 'none';
                localStorage.setItem('layoutWidth', 'none');
            }
            this.applyLayoutWidth();
            this.connect();
            this.loadCommandMeta();
            window.addEventListener('keydown', (e) => this.handleGlobalKeydown(e));
            this.$nextTick(() => this.scrollLog());
        },

        connect() {
            const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            this.ws = new WebSocket(`${proto}//${window.location.host}/ws`);
            this.ws.onmessage = (e) => this.onMessage(JSON.parse(e.data));
            this.ws.onclose = () => setTimeout(() => this.connect(), 1000);
            this.ws.onerror = () => {};
        },

        async loadCommandMeta() {
            try {
                const res = await fetch('/api/commands');
                const data = await res.json();
                this.commands = [];
                this.hints = {};
                for (const cmd of data) {
                    this.commands.push(cmd.name);
                    for (const alias of cmd.aliases || []) {
                        this.commands.push(alias);
                    }
                    if (cmd.hint_args && cmd.hint_args.length > 0) {
                        this.hints[cmd.name] = [cmd.name, ...cmd.hint_args];
                    }
                }
            } catch (_err) {
                // Fallback: commands will be empty until server responds
            }
        },

        onMessage(msg) {
            if (msg.type === 'state') {
                this.patterns = msg.patterns;
                this.bpm = msg.bpm;
                this.playing = msg.playing;
                if (msg.tracks) {
                    this.tracks = msg.tracks;
                    // Otherwise a new track with the name of a deleted one would start hidden
                    this.hiddenArrangerTracks = this.hiddenArrangerTracks.filter((name) =>
                        Object.hasOwn(this.tracks, name),
                    );
                }
                if (msg.octave_offset !== undefined) this.octaveOffset = msg.octave_offset;
                if (msg.drum_map) this.drumMap = msg.drum_map;
                if (msg.arrangement) {
                    this.arrangement.clips = msg.arrangement.clips;
                    this.arrangement.measure_steps = msg.arrangement.measure_steps;
                    this.arrangement.loop_start = msg.arrangement.loop_start;
                    this.arrangement.loop_end = msg.arrangement.loop_end;
                    this._rebuildClipsByTrack();
                }
                if (msg.song_mode !== undefined) this.song_mode = msg.song_mode;
                // Only the first message of a connection carries the view
                if (msg.view) this.applyView(msg.view);
                // Clear stale selection if pattern was deleted
                if (this.selectedPattern && !this.patterns[this.selectedPattern]) {
                    this.selectedPattern = null;
                }
                // Auto-select first pattern if nothing selected
                if (!this.selectedPattern) {
                    const names = Object.keys(this.patterns);
                    if (names.length > 0) this.selectedPattern = names[0];
                }
                // Clamp scrollIndex when patterns are deleted
                const maxScroll = Math.max(0, Object.keys(this.patterns).length - 1);
                if (this.scrollIndex > maxScroll) this.scrollIndex = maxScroll;
                if (this.showMidi) this.rebuildPianoRollNotes();
            } else if (msg.type === 'playhead') {
                this.currentStep = msg.step;
                this.scrollPlayheadIntoView();
                if (this.showMidi && this._pendingMidiNotes.length > 0) {
                    this.flushMidiLog();
                }
            } else if (msg.type === 'output') {
                this.log.push(msg.text);
                this.scrollLog();
            } else if (msg.type === 'mode') {
                this.activeView = msg.mode;
            } else if (msg.type === 'transport') {
                this.playing = msg.playing;
                this.bpm = msg.bpm;
                if (!msg.playing) {
                    this.currentStep = -1;
                }
            } else if (msg.type === 'ui') {
                if (msg.select) {
                    this.selectedPattern = msg.select;
                }
                if (msg.scroll === 'up') this.scrollUp();
                if (msg.scroll === 'down') this.scrollDown();
                if (msg.toggle === 'midi') this.toggleMidiMonitor();
                if (msg.toggle === 'help') {
                    this.showHelp = !this.showHelp;
                    this.showQuickStart = false;
                }
                if (msg.fold) this.collapsedPatterns[msg.fold] = true;
                if (msg.unfold) this.collapsedPatterns[msg.unfold] = false;
                if (msg.macro_edit) {
                    this.macroEditor = {
                        open: true,
                        name: msg.macro_edit,
                        commands: (msg.commands || []).join('\n'),
                        params: msg.params || [],
                    };
                }
                if (msg.tab) this.switchTab(msg.tab);
                if (msg.width) this.setLayoutWidth(msg.width);
                if (msg.macro_saved) {
                    this.macroEditor.open = false;
                }
                if (msg.explain) {
                    this.explainLines = msg.lines || [];
                    this.explainPage = 0;
                    this.showExplain = true;
                }
                if (msg.rack_focus) {
                    this.rackTrack = msg.rack_focus;
                }
                if (msg.arranger_show) this.showArrangerTrack(msg.arranger_show);
                if (msg.arranger_hide) this.hideArrangerTrack(msg.arranger_hide);
                if (msg.arranger_goto !== undefined && this.$refs.arrTimeline) {
                    this.$refs.arrTimeline.scrollLeft = msg.arranger_goto * this.barWidth;
                }
                if (msg.loop_start !== undefined) {
                    this.arrangement.loop_start = msg.loop_start;
                }
                if (msg.loop_end !== undefined) {
                    this.arrangement.loop_end = msg.loop_end;
                }
                if (msg.synth_patch && this.tracks[msg.synth_patch]) {
                    this.tracks[msg.synth_patch].patch = msg.patch;
                }
                if (msg.clear_log) {
                    this.log = [];
                    this.scrollLog();
                }
            } else if (msg.type === 'rack_focus') {
                this.rackTrack = msg.track;
                this.rackSound = msg.sound || null;
            } else if (msg.type === 'midi_out') {
                if (this.showMidi) {
                    this._pendingMidiNotes.push({
                        pattern: msg.pattern,
                        step: msg.step,
                        notes: msg.notes,
                        cc: msg.cc || [],
                    });
                    // Flush immediately when not playing (e.g. tap command)
                    if (!this.playing) {
                        this.flushMidiLog();
                    }
                }
            }
        },

        applyView(view) {
            this.activeView = view.mode;
            this.selectedPattern = view.selected_pattern;
            this.rackTrack = view.rack_track;
            this.rackSound = view.rack_sound;
            this.hiddenArrangerTracks = view.hidden_tracks;
            this.deselectHiddenClip();
        },

        dismissExplain() {
            this.showExplain = false;
            this.explainLines = [];
            this.explainPage = 0;
        },

        get explainTotalPages() {
            return Math.max(1, Math.ceil(this.explainLines.length / this.explainPageSize));
        },

        get explainPageLines() {
            const start = this.explainPage * this.explainPageSize;
            return this.explainLines.slice(start, start + this.explainPageSize);
        },

        explainNextPage() {
            if (this.explainPage < this.explainTotalPages - 1) this.explainPage++;
        },

        explainPrevPage() {
            if (this.explainPage > 0) this.explainPage--;
        },

        sendCommand(line) {
            if (!line.trim()) return;
            this.showExplain = false;
            this.activeTab = 'command';
            this.log.push(`> ${line}`);
            this.scrollLog();
            this.ws.send(JSON.stringify({ type: 'command', line }));
            // Add to history (avoid duplicates at end)
            if (this.commandHistory[this.commandHistory.length - 1] !== line) {
                this.commandHistory.push(line);
                localStorage.setItem('commandHistory', JSON.stringify(this.commandHistory));
            }
            this.historyIndex = -1;
            this.commandInput = '';
        },

        commands: [],
        drumNames: [
            'kick',
            'snare',
            'clap',
            'hihat',
            'ohh',
            'tom1',
            'tom2',
            'tom3',
            'crash',
            'ride',
            'cowbell',
            'rimshot',
        ],
        hints: {},

        handleCommandKeydown(event) {
            if (event.key === ' ' && this.commandInput === '') {
                event.preventDefault();
                this.sendCommand(this.playing ? 'stop' : 'play');
                return;
            }
            if (event.key === 'Tab') {
                event.preventDefault();
                this.tabComplete();
                return;
            }
            if (event.key === 'ArrowUp') {
                event.preventDefault();
                if (this.commandHistory.length === 0) return;
                if (this.historyIndex === -1) {
                    this.historyIndex = this.commandHistory.length - 1;
                } else if (this.historyIndex > 0) {
                    this.historyIndex--;
                }
                this.commandInput = this.commandHistory[this.historyIndex];
            } else if (event.key === 'ArrowDown') {
                event.preventDefault();
                if (this.historyIndex === -1) return;
                if (this.historyIndex < this.commandHistory.length - 1) {
                    this.historyIndex++;
                    this.commandInput = this.commandHistory[this.historyIndex];
                } else {
                    this.historyIndex = -1;
                    this.commandInput = '';
                }
            }
        },

        handleGlobalKeydown(event) {
            if (this.showExplain) {
                if (event.key === 'Escape') {
                    event.preventDefault();
                    this.dismissExplain();
                    return;
                }
                if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
                    event.preventDefault();
                    this.explainNextPage();
                    return;
                }
                if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
                    event.preventDefault();
                    this.explainPrevPage();
                    return;
                }
            }
            if (event.ctrlKey && event.key === ' ') {
                event.preventDefault();
                this.sendCommand(this.playing ? 'stop' : 'play');
            }
            if (event.ctrlKey && event.key === '`') {
                event.preventDefault();
                this.switchTab('toggle');
            }
            if (event.ctrlKey && event.key === 'p') {
                event.preventDefault();
                this.sendCommand('view pattern');
            }
            if (event.ctrlKey && event.key === 'a') {
                event.preventDefault();
                this.sendCommand('view arranger');
            }
            if (event.ctrlKey && event.key === 'r') {
                event.preventDefault();
                this.sendCommand('view rack');
            }
            if (event.ctrlKey && ['Digit1', 'Digit2', 'Digit3', 'Digit4'].includes(event.code)) {
                event.preventDefault();
                const idx = parseInt(event.code.slice(-1)) - 1;
                this.setLayoutWidth(this.layoutPresets[idx].value);
            }
            if (
                event.key === '?' &&
                !['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)
            ) {
                event.preventDefault();
                this.showQuickStart = false;
                this.sendCommand('help');
            }
            if (
                event.key === '/' &&
                !['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)
            ) {
                event.preventDefault();
                this.showHelp = false;
                this.showQuickStart = !this.showQuickStart;
            }
        },

        switchTab(target) {
            if (target === 'toggle' || !target) {
                this.activeTab = this.activeTab === 'command' ? 'ai' : 'command';
            } else if (target === 'command' || target === 'ai') {
                this.activeTab = target;
            }
        },

        setLayoutWidth(value) {
            this.layoutWidth = value;
            localStorage.setItem('layoutWidth', value);
            this.applyLayoutWidth();
        },

        applyLayoutWidth() {
            const el = document.querySelector('main');
            if (!el) return;
            if (this.layoutWidth === 'none') {
                el.style.removeProperty('max-width');
            } else {
                el.style.setProperty('max-width', this.layoutWidth, 'important');
            }
        },

        get helpContent() {
            return [
                [
                    {
                        title: 'Transport',
                        body:
                            'play                start playback\n' +
                            'stop                stop playback\n' +
                            'bpm <N>             set tempo',
                    },
                    {
                        title: 'Patterns',
                        body:
                            'new <name> [steps] [ch]   create pattern\n' +
                            'list                      show all patterns\n' +
                            'delete <name>             remove pattern\n' +
                            'mute <name>               toggle mute',
                    },
                    {
                        title: 'Editing',
                        body:
                            'put <pat> <steps> <notes> [vel] [gate]\n' +
                            'clear <pat> [steps]\n' +
                            'show <pat>',
                    },
                ],
                [
                    {
                        title: 'Generators',
                        body:
                            'euclid <pat> <hits> [notes] [vel]\n' +
                            'arp <pat> <notes> <up|down|updown|random>',
                    },
                    {
                        title: 'MIDI',
                        body:
                            'cc <ch> <cc#> <val>   control change\n' +
                            'pc <ch> <program>     program change\n' +
                            'panic                 all notes off',
                    },
                    {
                        title: 'Files',
                        body:
                            'save [file]           save session JSON\n' +
                            'load <file>           load session JSON\n' +
                            'run <file.txt>        run command script',
                    },
                    {
                        title: 'Steps',
                        body:
                            '0,4,8,12    individual\n' +
                            '0-15        range\n' +
                            '0-15:2      range with stride',
                    },
                ],
            ];
        },

        get quickStartContent() {
            const c = '<span class="qs-comment">';
            const e = '</span>';
            return [
                [
                    {
                        title: '1. Create a Pattern',
                        body:
                            `new drums 16 9       ${c}16 steps, ch 9 (drums)${e}\n` +
                            `new bass 16 0        ${c}16 steps, ch 0${e}`,
                    },
                    {
                        title: '2. Add Notes',
                        body:
                            `put drums 0,4,8,12 kick       ${c}four-on-floor${e}\n` +
                            `put drums 2,6,10,14 snare     ${c}backbeat${e}\n` +
                            `put bass 0 C3 100 2           ${c}note vel gate${e}`,
                    },
                    {
                        title: '3. Use Euclidean Rhythms',
                        body:
                            `euclid drums 5 hihat          ${c}5 hits spread evenly${e}\n` +
                            `euclid drums 3 kick 100       ${c}3 hits, vel 100${e}`,
                    },
                    {
                        title: '4. Play & Adjust',
                        body:
                            `play                  ${c}start playback${e}\n` +
                            `bpm 128               ${c}change tempo${e}\n` +
                            `stop                  ${c}stop playback${e}`,
                    },
                ],
                [
                    {
                        title: '5. Shape the Sound',
                        body:
                            `volume drums -20      ${c}lower velocity by 20${e}\n` +
                            `volume bass +50%      ${c}boost velocity 50%${e}\n` +
                            `swing drums 30        ${c}add swing feel${e}`,
                    },
                    {
                        title: '6. Arpeggios',
                        body:
                            `arp bass C3,E3,G3 up          ${c}ascending${e}\n` +
                            `arp bass C3,E3,G3 updown       ${c}bounce${e}`,
                    },
                    {
                        title: '7. Save & Load',
                        body:
                            `save mysong           ${c}save to file${e}\n` +
                            `load mysong           ${c}restore session${e}`,
                    },
                    {
                        title: 'Tips',
                        body:
                            `${c}Space in cmd input = play/stop${e}\n` +
                            `${c}Tab = autocomplete commands${e}\n` +
                            `${c}Up/Down = command history${e}\n` +
                            `${c}Steps: 0,4,8 or 0-15 or 0-15:2${e}`,
                    },
                ],
            ];
        },

        get shortcuts() {
            return [
                { keys: 'Ctrl+Space', label: 'Play/Stop' },
                { keys: 'Ctrl+`', label: 'Switch Tab' },
                { keys: 'Ctrl+1-4', label: 'Width' },
                { keys: 'Ctrl+P/A/R', label: 'View' },
                { keys: '/', label: 'Quick Start' },
                { keys: '?', label: 'Help' },
            ];
        },

        tabComplete() {
            const input = this.commandInput;
            const parts = input.split(/\s+/);
            const isFirstWord = parts.length <= 1;
            const partial = parts[parts.length - 1].toLowerCase();

            let candidates = [];
            if (isFirstWord) {
                candidates = this.commands.filter((c) => c.startsWith(partial));
            } else {
                // Complete pattern names, then drum names
                const patNames = Object.keys(this.patterns);
                candidates = patNames.filter((n) => n.toLowerCase().startsWith(partial));
                if (candidates.length === 0) {
                    candidates = this.drumNames.filter((n) => n.startsWith(partial));
                }
            }

            if (candidates.length === 1) {
                parts[parts.length - 1] = candidates[0];
                this.commandInput = parts.join(' ') + ' ';
            } else if (candidates.length > 1) {
                // Find common prefix
                let prefix = candidates[0];
                for (const c of candidates) {
                    while (!c.startsWith(prefix)) {
                        prefix = prefix.slice(0, -1);
                    }
                }
                if (prefix.length > partial.length) {
                    parts[parts.length - 1] = prefix;
                    this.commandInput = parts.join(' ');
                }
            }
        },

        async sendAI(message) {
            if (!message.trim()) return;
            this.activeTab = 'ai';
            this.aiLoading = true;
            this.aiLog.push(`\uD83E\uDD16 ${message}`);
            this.scrollAiLog();
            try {
                const res = await fetch('/api/ai', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        message,
                        context: {
                            selectedPattern: this.selectedPattern,
                            playing: this.playing,
                            bpm: this.bpm,
                            patternNames: this.patternNames,
                            recentCommands: this.commandHistory.slice(-20),
                        },
                    }),
                });
                const data = await res.json();
                if (data.comments) {
                    data.comments.forEach((c) => this.aiLog.push(`  💬 ${c}`));
                }
                if (data.commands) {
                    data.commands.forEach((cmd) => this.aiLog.push(`  > ${cmd}`));
                }
                if (data.output) {
                    data.output.forEach((line) => this.aiLog.push(line));
                }
                if (data.detail) {
                    this.aiLog.push(`Error: ${data.detail}`);
                }
            } catch (err) {
                this.aiLog.push(`Error: ${err.message}`);
            }
            this.aiLoading = false;
            this.aiInput = '';
            this.scrollAiLog();
        },

        async saveSession() {
            try {
                const res = await fetch('/api/session');
                const data = await res.json();
                const blob = new Blob([JSON.stringify(data, null, 2)], {
                    type: 'application/json',
                });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = 'session.json';
                a.click();
                URL.revokeObjectURL(url);
                this.log.push('  \u2713 Session saved');
                this.scrollLog();
            } catch (err) {
                this.log.push(`Error saving: ${err.message}`);
                this.scrollLog();
            }
        },

        async loadSession(event) {
            const file = event.target.files[0];
            if (!file) return;
            try {
                const text = await file.text();
                JSON.parse(text); // validate JSON before sending
                const res = await fetch('/api/session', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: text,
                });
                const result = await res.json();
                this.log = [`  \u2713 ${result.message}`];
                this.scrollLog();
            } catch (err) {
                this.log.push(`Error loading: ${err.message}`);
                this.scrollLog();
            }
            // Reset file input so same file can be loaded again
            event.target.value = '';
        },

        scrollLog() {
            // Cap log size and persist
            if (this.log.length > 500) {
                this.log = this.log.slice(-500);
            }
            localStorage.setItem('log', JSON.stringify(this.log));
            this.$nextTick(() => {
                const container = this.$refs.logContainer;
                if (container) {
                    container.scrollTop = container.scrollHeight;
                }
            });
        },

        scrollAiLog() {
            if (this.aiLog.length > 500) {
                this.aiLog = this.aiLog.slice(-500);
            }
            localStorage.setItem('aiLog', JSON.stringify(this.aiLog));
            this.$nextTick(() => {
                const container = this.$refs.aiLogContainer;
                if (container) {
                    container.scrollTop = container.scrollHeight;
                }
            });
        },

        toggleMidiMonitor() {
            this.showMidi = !this.showMidi;
            if (!this.showMidi) {
                this.midiLog = [];
                this._pendingMidiNotes = [];
            }
        },

        flushMidiLog() {
            // Group accumulated midi_out events by pattern, format as one log line per step
            const groups = this._pendingMidiNotes;
            this._pendingMidiNotes = [];
            if (groups.length === 0) return;

            // All groups share the same step (they fired on the same sequencer tick)
            const step = groups[0].step;
            const parts = [];
            for (const g of groups) {
                const strs = [];
                // Note info
                for (const n of g.notes) {
                    const name = n.ch === 9 ? this.drumName(n.note) : n.name;
                    let s = name + '(' + n.note + ') v' + n.vel;
                    if (n.gate !== 1) s += ' g' + n.gate;
                    if (n.swing > 0) s += ' sw' + n.swing;
                    strs.push(s);
                }
                // CC info
                for (const c of g.cc || []) {
                    strs.push('CC' + c.cc + '=' + c.value);
                }
                if (strs.length > 0) {
                    parts.push(g.pattern + ': ' + strs.join(', '));
                }
            }
            const stepLabel = step < 0 ? '  ·' : String(step).padStart(3);
            const line = stepLabel + ' │ ' + parts.join('  ·  ');
            this.midiLog.push(line);
            if (this.midiLog.length > this.midiLogMax) {
                this.midiLog = this.midiLog.slice(-this.midiLogMax);
            }
            this.scrollMidiLog();
        },

        scrollMidiLog() {
            this.$nextTick(() => {
                const el = this.$refs.midiLogContainer;
                if (el) el.scrollTop = el.scrollHeight;
            });
        },

        scrollPlayheadIntoView() {
            this.$nextTick(() => {
                const el = document.querySelector('.grid-cell.playhead');
                if (el) {
                    el.scrollIntoView({ inline: 'nearest', block: 'nearest', behavior: 'smooth' });
                }
            });
        },

        selectPattern(name) {
            this.selectedPattern = name;
            this.scrollToPattern(name);
        },

        scrollUp() {
            if (this.scrollIndex > 0) this.scrollIndex--;
        },

        scrollDown() {
            if (this.scrollIndex < this.patternNames.length - 1) this.scrollIndex++;
        },

        scrollToPattern(name) {
            const idx = this.patternNames.indexOf(name);
            if (idx >= 0) this.scrollIndex = idx;
        },

        get visiblePatterns() {
            return this.patternNames.slice(this.scrollIndex);
        },

        get selectedPatternData() {
            if (!this.selectedPattern || !this.patterns[this.selectedPattern]) return null;
            return this.patterns[this.selectedPattern];
        },

        getStepDensity(pat) {
            if (!pat) return [];
            const result = [];
            for (let s = 0; s < pat.steps; s++) {
                const stepData = pat.data[String(s)];
                result.push(stepData && stepData.length > 0);
            }
            return result;
        },

        togglePattern(name) {
            this.collapsedPatterns[name] = !this.collapsedPatterns[name];
        },

        saveMacro() {
            const commands = this.macroEditor.commands.split('\n').filter((l) => l.trim());
            this.ws.send(
                JSON.stringify({
                    type: 'macro_save',
                    name: this.macroEditor.name,
                    commands,
                }),
            );
        },

        cancelMacroEdit() {
            this.macroEditor.open = false;
        },

        isCollapsed(name) {
            return !!this.collapsedPatterns[name];
        },

        // Grid helpers for a specific pattern
        getGridNotes(pat) {
            if (!pat) return [];
            const notes = new Set();
            for (const stepNotes of Object.values(pat.data)) {
                for (const [note] of stepNotes) {
                    notes.add(note);
                }
            }
            return [...notes].sort((a, b) => b - a);
        },

        noteName(midi) {
            const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
            const octave = Math.floor(midi / 12) + this.octaveOffset;
            return names[midi % 12] + octave;
        },

        drumName(midi) {
            return this.drumMap[midi] || this.noteName(midi);
        },

        noteLabelFor(midi, channel) {
            if (channel === 9) return this.drumName(midi) + ' ' + this.noteName(midi);
            return this.noteName(midi);
        },

        hasNoteIn(pat, step, note) {
            if (!pat) return false;
            const stepData = pat.data[String(step)];
            if (!stepData) return false;
            return stepData.some(([n]) => n === note);
        },

        getVelocity(pat, step, note) {
            if (!pat) return 0;
            const stepData = pat.data[String(step)];
            if (!stepData) return 0;
            const entry = stepData.find(([n]) => n === note);
            return entry ? entry[1] : 0;
        },

        velOpacity(pat, step, note) {
            const vel = this.getVelocity(pat, step, note);
            // Map 0-127 to 0.35-1.0
            return 0.35 + (vel / 127) * 0.65;
        },

        get patternNames() {
            return Object.keys(this.patterns);
        },

        get commandHint() {
            const input = this.commandInput.trim();
            if (!input) return 'Type a command or press Tab to complete';

            const parts = input.split(/\s+/);
            const cmd = parts[0].toLowerCase();
            const argc = parts.length - 1;
            const patNames = Object.keys(this.patterns);

            const schema = this.hints[cmd];
            if (!schema) {
                if (argc === 0) {
                    const matches = Object.keys(this.hints).filter((c) => c.startsWith(cmd));
                    if (matches.length > 0 && matches.length <= 5) {
                        return matches.join('  ');
                    }
                }
                return '';
            }

            // Build hint with completed args dimmed, next arg highlighted
            let hint = '';
            const needsPattern = schema.length > 1 && schema[1].includes('pattern');
            for (let i = 0; i < schema.length; i++) {
                if (i > 0) hint += ' ';
                if (i <= argc) {
                    // Already typed — show what they typed
                    hint += parts[i] || '';
                } else if (i === argc + 1) {
                    // Next expected arg — show options if applicable
                    if (needsPattern && i === 1 && patNames.length > 0) {
                        hint += '[' + patNames.join('|') + ']';
                    } else {
                        hint += schema[i];
                    }
                } else {
                    hint += schema[i];
                }
            }
            return hint;
        },

        // ── Rack view helpers ──────────────────────────────────
        normParam(value, paramName) {
            if (typeof value !== 'number') return 0;
            if (
                paramName === 'volume' ||
                paramName === 'sustain' ||
                paramName === 'resonance' ||
                paramName === 'env_amt'
            ) {
                return Math.min(Math.max(value, 0), 1);
            }
            if (paramName === 'detune') return Math.min(Math.max(value / 100, 0), 1);
            if (paramName === 'cutoff') return Math.min(Math.max(value / 20000, 0), 1);
            if (
                paramName === 'attack' ||
                paramName === 'decay' ||
                paramName === 'release' ||
                paramName.endsWith('_attack') ||
                paramName.endsWith('_decay')
            ) {
                return Math.min(Math.max(value / 2, 0), 1);
            }
            return Math.min(Math.max(value, 0), 1);
        },

        isKitPatch() {
            if (!this.rackTrack || !this.tracks[this.rackTrack]) return false;
            const patch = this.tracks[this.rackTrack].patch;
            return Object.values(patch).some((v) => typeof v === 'object' && v !== null);
        },

        kitSounds() {
            if (!this.rackTrack || !this.tracks[this.rackTrack]) return [];
            const patch = this.tracks[this.rackTrack].patch;
            return Object.entries(patch)
                .filter(([, v]) => typeof v === 'object' && v !== null)
                .map(([name, slot]) => ({ name, ...slot }));
        },

        kitSoundSummary(slot) {
            const skip = new Set([
                'engine',
                'file',
                'volume',
                'pan',
                'attack',
                'cutoff',
                'resonance',
            ]);
            const parts = [];
            for (const [k, v] of Object.entries(slot)) {
                if (k === 'name' || skip.has(k)) continue;
                if (typeof v === 'number')
                    parts.push(k + '=' + (v < 1 && v !== 0 ? v.toFixed(3) : Number(v.toFixed(2))));
                else if (typeof v === 'string' && v) parts.push(k + '=' + v);
            }
            return parts.join('  ');
        },

        rackSoundPatch() {
            if (!this.rackSound || !this.rackTrack || !this.tracks[this.rackTrack]) return null;
            const slot = this.tracks[this.rackTrack].patch[this.rackSound];
            return typeof slot === 'object' && slot !== null ? slot : null;
        },

        knobArc(value, paramName) {
            const t = this.normParam(value, paramName);
            const startAngle = -135;
            const endAngle = -135 + t * 270;
            const toRad = (deg) => (deg * Math.PI) / 180;
            const r = 15;
            const cx = 22;
            const cy = 22;
            const x1 = cx + r * Math.sin(toRad(startAngle));
            const y1 = cy - r * Math.cos(toRad(startAngle));
            const x2 = cx + r * Math.sin(toRad(endAngle));
            const y2 = cy - r * Math.cos(toRad(endAngle));
            const largeArc = t * 270 > 180 ? 1 : 0;
            if (t <= 0) return '';
            if (t >= 1) {
                const xMid = cx + r * Math.sin(toRad(0));
                const yMid = cy - r * Math.cos(toRad(0));
                return `M ${x1} ${y1} A ${r} ${r} 0 1 1 ${xMid} ${yMid} A ${r} ${r} 0 1 1 ${x2} ${y2}`;
            }
            return `M ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2}`;
        },

        knobTip(value, paramName) {
            const t = this.normParam(value, paramName);
            const angle = -135 + t * 270;
            const toRad = (deg) => (deg * Math.PI) / 180;
            const r = 10;
            return {
                x: 22 + r * Math.sin(toRad(angle)),
                y: 22 - r * Math.cos(toRad(angle)),
            };
        },

        // ── Arranger view helpers ──────────────────────────────────────
        get totalBars() {
            const maxMeasure = Object.keys(this.arrangement.clips || {})
                .map(Number)
                .reduce((a, b) => Math.max(a, b), 15);
            return maxMeasure + 5;
        },

        get visibleArrangerTracks() {
            return Object.fromEntries(
                Object.entries(this.tracks).filter(
                    ([name]) => !this.hiddenArrangerTracks.includes(name),
                ),
            );
        },

        showArrangerTrack(trackName) {
            this.hiddenArrangerTracks = this.hiddenArrangerTracks.filter(
                (name) => name !== trackName,
            );
        },

        hideArrangerTrack(trackName) {
            this.showArrangerTrack(trackName); // so that a repeated hide adds it only once
            this.hiddenArrangerTracks.push(trackName);
            this.deselectHiddenClip();
        },

        deselectHiddenClip() {
            if (this.hiddenArrangerTracks.includes(this.selectedClip?.track)) {
                this.selectedClip = null;
            }
        },

        _rebuildClipsByTrack() {
            const byTrack = {};
            const clips = this.arrangement.clips || {};
            for (const [measureStr, trackClips] of Object.entries(clips)) {
                const bar = parseInt(measureStr);
                for (const [trackName, clip] of Object.entries(trackClips)) {
                    if (!byTrack[trackName]) byTrack[trackName] = [];
                    byTrack[trackName].push({ bar, ...clip });
                }
            }
            for (const arr of Object.values(byTrack)) arr.sort((a, b) => a.bar - b.bar);
            this.clipsByTrack = byTrack;
        },

        getClipsForTrack(trackName) {
            return this.clipsByTrack[trackName] || [];
        },

        clipStyle(clip) {
            const left = clip.bar * this.barWidth + 2;
            const stepCount =
                clip.end !== null ? clip.end - clip.start + 1 : this.arrangement.measure_steps;
            const width = Math.max(
                16,
                Math.round((stepCount / this.arrangement.measure_steps) * this.barWidth) - 4,
            );
            return `left:${left}px; width:${width}px`;
        },

        clipLabel(clip) {
            if (clip.pattern.length > 10) return clip.pattern.slice(0, 9) + '\u2026';
            return clip.pattern;
        },

        selectClip(trackName, bar, clip) {
            this.selectedClip = { track: trackName, bar, clip };
        },

        arrangerPlayheadPx() {
            if (!this.playing || this.currentStep < 0) return -2;
            const ms = this.arrangement.measure_steps;
            let step = this.currentStep;
            // In pattern (non-song) mode, wrap step within the loop range
            // so the playhead stays visible instead of running off-screen
            if (!this.song_mode) {
                const loopStart = this.arrangement.loop_start || 0;
                const loopEnd = this.arrangement.loop_end;
                if (loopEnd !== undefined && loopEnd !== null) {
                    const loopLen = (loopEnd - loopStart + 1) * ms;
                    if (loopLen > 0) {
                        step = loopStart * ms + (step % loopLen);
                    }
                }
            }
            const measure = Math.floor(step / ms);
            const stepInMeasure = step % ms;
            return measure * this.barWidth + (stepInMeasure / ms) * this.barWidth;
        },

        rackAdsrPath() {
            const track = this.rackTrack && this.tracks[this.rackTrack];
            if (!track) return '';
            const p = track.patch;
            const a = Math.min((p.attack || 0.01) * 30, 25);
            const d = Math.min((p.decay || 0.15) * 20, 20);
            const s = (p.sustain !== undefined ? p.sustain : 0.5) * 30;
            const r = Math.min((p.release || 0.25) * 20, 20);
            const top = 5;
            const base = 38;
            const x0 = 5;
            const x1 = x0 + a;
            const x2 = x1 + d;
            const x3 = x2 + 30;
            const x4 = x3 + r;
            const sy = base - s;
            return `M ${x0} ${base} L ${x1} ${top} L ${x2} ${sy} L ${x3} ${sy} L ${x4} ${base}`;
        },
    };
}
