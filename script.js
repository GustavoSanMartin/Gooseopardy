const STORAGE_KEY = 'gooseopardy_autosave_v1';

function createEmptyJeopardySet() {
    return Array.from({ length: 6 }, () => ({
        name: "",
        clues: Array.from({ length: 5 }, () => ({
            question: "",
            answer: "",
            isDailyDouble: false
        }))
    }));
}

function getDefaultGameData() {
    return {
        single: createEmptyJeopardySet(),
        double: createEmptyJeopardySet(),
        final: { category: "", question: "", answer: "" }
    };
}

function isValidGameData(data) {
    return (
        data &&
        typeof data === 'object' &&
        Array.isArray(data.single) &&
        data.single.length === 6 &&
        Array.isArray(data.double) &&
        data.double.length === 6 &&
        typeof data.final === 'object' &&
        data.final !== null
    );
}

function loadInitialData() {
    try {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved) {
            const parsed = JSON.parse(saved);
            if (isValidGameData(parsed)) {
                return {
                    single: parsed.single,
                    double: parsed.double,
                    final: { category: "", question: "", answer: "", ...parsed.final }
                };
            }
        }
    } catch (err) {
        console.warn("Could not restore auto-saved game:", err);
    }
    return getDefaultGameData();
}

let gameData = loadInitialData();
let isDirty = false;
let currentTab = 'single';

function markDirty() {
    isDirty = true;
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(gameData));
    } catch (err) {
        console.warn("Auto-save failed (storage full or unavailable):", err);
    }
}

function switchTab(tabName, btnElement) {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    if (btnElement) btnElement.classList.add('active');
    currentTab = tabName;

    const isFinal = tabName === 'final';
    document.getElementById('gridContainer').classList.toggle('hidden', isFinal);
    document.getElementById('finalContainer').classList.toggle('hidden', !isFinal);

    if (isFinal) {
        renderFinalFields();
    } else {
        renderGrid(tabName);
    }
}

function renderGrid(type) {
    const container = document.getElementById('gridContainer');
    container.innerHTML = '';
    const fragment = document.createDocumentFragment();
    const multiplier = type === 'double' ? 400 : 200;

    gameData[type].forEach((cat, catIdx) => {
        const col = document.createElement('div');
        col.className = 'column';

        const nameInput = document.createElement('input');
        nameInput.className = 'category-name';
        nameInput.value = cat.name;
        nameInput.placeholder = "New Category";
        nameInput.style.opacity = cat.name.trim() ? '1' : '0.5';

        nameInput.oninput = (e) => {
            const val = e.target.value;
            gameData[type][catIdx].name = val;
            e.target.style.opacity = val.trim() ? '1' : '0.5';
            markDirty();
        };
        col.appendChild(nameInput);

        cat.clues.forEach((clue, clueIdx) => {
            const card = document.createElement('div');
            card.className = 'clue-card';

            const headerRow = document.createElement('div');
            headerRow.className = 'clue-header';

            const valSpan = document.createElement('span');
            valSpan.className = 'clue-value';
            valSpan.textContent = `$${(clueIdx + 1) * multiplier}`;
            headerRow.appendChild(valSpan);

            const badge = document.createElement('div');
            badge.className = `dd-badge ${clue.isDailyDouble ? 'active' : ''}`;
            badge.textContent = clue.isDailyDouble ? "★ DD" : "☆ DD";
            badge.onclick = () => {
                const newState = !gameData[type][catIdx].clues[clueIdx].isDailyDouble;
                gameData[type][catIdx].clues[clueIdx].isDailyDouble = newState;
                badge.classList.toggle('active', newState);
                badge.textContent = newState ? "★ DD" : "☆ DD";
                markDirty();
            };
            headerRow.appendChild(badge);
            card.appendChild(headerRow);

            const qArea = document.createElement('textarea');
            qArea.className = 'question-input';
            qArea.placeholder = "Clue...";
            qArea.value = clue.question;
            qArea.oninput = (e) => {
                gameData[type][catIdx].clues[clueIdx].question = e.target.value;
                markDirty();
            };
            card.appendChild(qArea);

            const aArea = document.createElement('input');
            aArea.className = 'answer-input';
            aArea.type = "text";
            aArea.placeholder = "Answer...";
            aArea.value = clue.answer;
            aArea.oninput = (e) => {
                gameData[type][catIdx].clues[clueIdx].answer = e.target.value;
                markDirty();
            };
            card.appendChild(aArea);

            col.appendChild(card);
        });

        fragment.appendChild(col);
    });

    container.appendChild(fragment);
}

function renderFinalFields() {
    document.getElementById('finalCat').value = gameData.final.category || "";
    document.getElementById('finalQ').value = gameData.final.question || "";
    document.getElementById('finalA').value = gameData.final.answer || "";
}

function updateFinal(field, value) {
    gameData.final[field] = value;
    markDirty();
}

function exportJSON() {
    const dataStr = JSON.stringify(gameData, null, 2);
    const blob = new Blob([dataStr], { type: "application/json" });
    const url = URL.createObjectURL(blob);

    const link = document.createElement('a');
    link.href = url;
    link.download = "gooseopardy_game.json";
    link.click();

    URL.revokeObjectURL(url);
    isDirty = false;
}

function importJSON(event) {
    const fileInput = event.target;
    const file = fileInput.files[0];
    if (!file) return;

    if (isDirty && !confirm("You have unexported changes. Load anyway?")) {
        fileInput.value = '';
        return;
    }

    const reader = new FileReader();
    reader.onload = function (e) {
        try {
            const imported = JSON.parse(e.target.result);
            if (!isValidGameData(imported)) {
                throw new Error("Invalid Gooseopardy file structure.");
            }
            // Strip legacy `value` properties if importing an older JSON file
            const cleanRound = (round) => round.map(cat => ({
                name: cat.name || "",
                clues: cat.clues.map(({ question = "", answer = "", isDailyDouble = false }) => ({
                    question,
                    answer,
                    isDailyDouble: Boolean(isDailyDouble)
                }))
            }));

            gameData = {
                single: cleanRound(imported.single),
                double: cleanRound(imported.double),
                final: { category: "", question: "", answer: "", ...imported.final }
            };

            localStorage.setItem(STORAGE_KEY, JSON.stringify(gameData));
            isDirty = false;
            switchTab(currentTab, document.querySelector('.tab.active'));
            alert("Game loaded successfully!");
        } catch (err) {
            alert(`Error loading file: ${err.message}`);
        } finally {
            fileInput.value = '';
        }
    };
    reader.readAsText(file);
}

// Optional: attach to a "Clear Board" button if you add one in HTML
function resetBoard() {
    if (!confirm("Clear the entire board and start fresh?")) return;
    gameData = getDefaultGameData();
    localStorage.removeItem(STORAGE_KEY);
    isDirty = false;
    switchTab(currentTab, document.querySelector('.tab.active'));
}

window.onbeforeunload = function (e) {
    if (isDirty) {
        e.preventDefault();
        return "";
    }
};

// Initial Render
renderGrid('single');
