let gameData = {
    single: createEmptyJeopardySet(100),
    double: createEmptyJeopardySet(200),
    final: { category: "", question: "", answer: "" }
};

function createEmptyJeopardySet(multiplier) {
    return Array.from({ length: 6 }, () => ({
        name: "",
        clues: Array.from({ length: 5 }, (_, j) => ({
            question: "",
            answer: "",
            isDailyDouble: false,
            value: (j + 1) * multiplier
        }))
    }));
}

let isDirty = false;
let currentTab = 'single';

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
            valSpan.textContent = `$${clue.value}`;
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

function markDirty() {
    isDirty = true;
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

    if (isDirty && !confirm("You have unsaved changes. Load anyway?")) {
        fileInput.value = '';
        return;
    }

    const reader = new FileReader();
    reader.onload = function (e) {
        try {
            const imported = JSON.parse(e.target.result);
            if (!Array.isArray(imported.single) || !Array.isArray(imported.double) || typeof imported.final !== 'object') {
                throw new Error("Invalid Gooseopardy file structure.");
            }
            gameData = {
                single: imported.single,
                double: imported.double,
                final: { category: "", question: "", answer: "", ...imported.final }
            };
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

window.onbeforeunload = function (e) {
    if (isDirty) {
        e.preventDefault();
        return "";
    }
};

// Initial Render
renderGrid('single');