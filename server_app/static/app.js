"use strict";

const $ = id => document.getElementById(id);
let classes = [], currentClass = null, active = null, savedExam = null;
let currentQuestion = null, currentView = "classView", busy = false, advanceTimer = null, pendingStart = null;
let chapterProgress = null, chapterProgressRequest = 0;
const csrf = document.querySelector('meta[name="csrf-token"]').content;

async function api(path, data) {
    const response = await fetch(path, {
        method: data === undefined ? "GET" : "POST", credentials: "same-origin", cache: "no-store",
        headers: data === undefined ? {} : {"Content-Type": "application/json", "X-CSRFToken": csrf},
        ...(data === undefined ? {} : {body: JSON.stringify(data)})
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "The server could not complete that request. Please try again.");
    return result;
}

async function run(action) {
    if (busy) return;
    busy = true;
    document.body.setAttribute("aria-busy", "true");
    $("storageNotice").hidden = true;
    try { await action(); }
    catch (error) {
        $("storageNotice").textContent = error.message || "Could not reach the server. Check the connection and try again.";
        $("storageNotice").hidden = false;
    } finally {
        busy = false;
        document.body.removeAttribute("aria-busy");
    }
}

function cancelAdvance() { clearTimeout(advanceTimer); advanceTimer = null; }
function selectedMode() { return document.querySelector('input[name="mode"]:checked').value; }
function setupSection() { return currentClass.sections.find(s => s.id === document.querySelector('input[name="section"]:checked')?.value); }
function setupChapter() { return setupSection().chapters.find(c => c.id === document.querySelector('input[name="chapter"]:checked')?.value); }

function updateResume() {
    const visible = savedExam && ["classView", "setupView"].includes(currentView) && (!currentClass || currentClass.id === savedExam.classId);
    $("resumeCard").hidden = !visible;
    $("quitSavedExamButton").hidden = !visible || savedExam.status === "complete";
    if (!visible) return;
    $("resumeTitle").textContent = savedExam.section.id + (savedExam.status === "complete" ? " exam results" : " exam in progress");
    $("resumeDetail").textContent = (savedExam.total - savedExam.remaining) + " of 100 questions answered";
    $("resumeButton").textContent = savedExam.status === "complete" ? "View results" : "Resume exam";
}

function showView(id) {
    cancelAdvance();
    currentView = id;
    for (const view of ["classView", "setupView", "progressView", "quizView", "resultsView"]) $(view).hidden = view !== id;
    $("sessionStats").hidden = id !== "quizView";
    $("homeButton").hidden = id === "classView";
    $("homeButton").textContent = id === "setupView" ? "Question banks" : id === "progressView" ? "Back to setup" : "New session";
    updateResume();
    window.scrollTo({top: 0, behavior: "instant"});
}

function clearQuestion() {
    currentQuestion = null;
    $("questionText").textContent = "";
    $("answerButtons").replaceChildren();
    $("feedbackBox").textContent = "";
    $("answerReview").replaceChildren();
}

function showClasses() {
    active = null;
    currentClass = null;
    clearQuestion();
    $("breadcrumb").textContent = "Power engineering practice and section exams";
    showView("classView");
    $("classHeading").focus({preventScroll: true});
}

function renderOptions(id, name, items, selected, change) {
    $(id).replaceChildren();
    for (const item of items) {
        const label = document.createElement("label");
        label.className = "selection-option";
        const input = document.createElement("input");
        input.type = "radio"; input.name = name; input.value = item.id; input.checked = item.id === selected;
        input.addEventListener("change", () => {pendingStart = null; change();});
        const title = document.createElement("strong"); title.textContent = item.name;
        const detail = document.createElement("span"); detail.className = "selection-detail";
        detail.textContent = item.count.toLocaleString() + " questions";
        label.append(input, title, detail); $(id).append(label);
    }
}

function updateSetupSummary() {
    const section = setupSection(), exam = selectedMode() === "exam";
    $("chapterField").hidden = exam; $("chapterField").disabled = exam;
    $("startButton").textContent = exam ? "Start 100 random questions" : "Start chapter";
    const headline = document.createElement("p"), detail = document.createElement("p");
    detail.className = "detail";
    headline.textContent = exam ? "100 random questions from " + section.id + ". Your percentage updates as you answer." : setupChapter().count.toLocaleString() + " questions";
    detail.textContent = exam
        ? (currentClass.hasChapters ? "A roughly equal mix, grouped by chapter. " : "") + "Questions you have not used come first. Repeats are kept to a minimum."
        : "Start fresh with all questions in this chapter, in a random order. Your answer history is kept.";
    $("setupSummary").replaceChildren(headline, detail);
}

function updateChapters() {
    const chapters = setupSection().chapters;
    renderOptions("chapterOptions", "chapter", chapters, chapters[0].id, updateSetupSummary);
    renderChapterHints();
    updateSetupSummary();
}

function renderChapterHints() {
    for (const label of $("chapterOptions").children) {
        label.classList.remove("has-least-badge");
        label.querySelector(".chapter-least-badge")?.remove();
    }
    if (!currentClass?.hasChapters || chapterProgress?.classId !== currentClass.id) return;
    const chapters = chapterProgress.sections.find(section => section.id === setupSection().id)?.chapters.filter(chapter => chapter.total > 0) || [];
    if (!chapters.length) return;
    // Compare exact counts, not rounded display percentages. Mark genuine ties.
    const least = chapters.reduce((lowest, chapter) => chapter.understood * lowest.total < lowest.understood * chapter.total ? chapter : lowest);
    if (least.understood === least.total) return;
    for (const label of $("chapterOptions").children) {
        const chapter = chapters.find(item => item.id === label.querySelector("input").value);
        if (!chapter || chapter.understood * least.total !== least.understood * chapter.total) continue;
        const badge = document.createElement("span"); badge.className = "chapter-least-badge";
        const percent = document.createElement("strong"); percent.textContent = chapter.percent.toLocaleString() + "%";
        const text = document.createElement("span"); text.textContent = "Least understood";
        badge.append(percent, text);
        badge.title = chapter.understood.toLocaleString() + " of " + chapter.total.toLocaleString() + " understood";
        label.classList.add("has-least-badge"); label.append(badge);
    }
}

async function refreshChapterHints() {
    const request = ++chapterProgressRequest, classId = currentClass.id;
    chapterProgress = null;
    renderChapterHints();
    if (!currentClass.hasChapters) return;
    try {
        const report = await api("/api/progress/" + classId + "/");
        if (request !== chapterProgressRequest || currentClass?.id !== classId) return;
        chapterProgress = report;
        renderChapterHints();
    } catch (_) {
        // An unavailable hint must not prevent choosing or starting a chapter.
        // No badge is shown until actual understanding data can be loaded.
    }
}

function showSetup(classId, sectionId) {
    active = null; clearQuestion(); pendingStart = null;
    chapterProgress = null;
    currentClass = classes.find(bank => bank.id === classId);
    $("setupHeading").textContent = currentClass.name + " — set up your session";
    $("breadcrumb").textContent = currentClass.name + " question bank";
    renderOptions("sectionOptions", "section", currentClass.sections, sectionId || currentClass.sections[0].id, updateChapters);
    $("chapterModeCard").hidden = !currentClass.hasChapters;
    document.querySelector('input[value="chapter"]').disabled = !currentClass.hasChapters;
    if (!currentClass.hasChapters) document.querySelector('input[value="exam"]').checked = true;
    updateChapters(); showView("setupView"); $("setupHeading").focus({preventScroll: true});
    void refreshChapterHints();
}

function understandingBar(summary, label) {
    const meter = document.createElement("span");
    meter.className = "understanding-bar";
    meter.setAttribute("role", "progressbar");
    meter.setAttribute("aria-label", label + " understanding");
    meter.setAttribute("aria-valuemin", "0");
    meter.setAttribute("aria-valuemax", String(summary.total || 1));
    meter.setAttribute("aria-valuenow", String(summary.understood));
    meter.setAttribute("aria-valuetext", summary.understood + " of " + summary.total + " understood; " + summary.needsPractice + " need practice; " + summary.notTried + " not tried");
    const green = document.createElement("span");
    green.className = "understanding-fill";
    green.style.width = (summary.total ? 100 * summary.understood / summary.total : 0) + "%";
    meter.append(green);
    return meter;
}

function progressTable(section) {
    const table = document.createElement("table");
    table.className = "understanding-table";
    table.setAttribute("role", "table");
    const caption = document.createElement("caption");
    caption.className = "visually-hidden";
    caption.textContent = section.id + " chapter understanding";
    const head = document.createElement("thead"), headerRow = document.createElement("tr"), body = document.createElement("tbody");
    head.setAttribute("role", "rowgroup"); body.setAttribute("role", "rowgroup"); headerRow.setAttribute("role", "row");
    for (const title of ["Chapter", "Total questions", "Total understood", "% understood"]) {
        const cell = document.createElement("th");
        cell.scope = "col"; cell.setAttribute("role", "columnheader"); cell.textContent = title; headerRow.append(cell);
    }
    head.append(headerRow);
    for (const chapter of section.chapters) {
        const row = document.createElement("tr"); row.setAttribute("role", "row"); row.dataset.chapter = chapter.id;
        const name = document.createElement("th"); name.scope = "row"; name.setAttribute("role", "rowheader");
        const label = document.createElement("span"); label.className = "understanding-chapter"; label.textContent = chapter.name;
        const detail = document.createElement("span"); detail.className = "understanding-detail";
        detail.textContent = chapter.needsPractice.toLocaleString() + " need practice · " + chapter.notTried.toLocaleString() + " not tried";
        name.append(label, understandingBar(chapter, chapter.name), detail); row.append(name);
        for (const [key, title, value] of [["total", "Total questions", chapter.total.toLocaleString()], ["understood", "Total understood", chapter.understood.toLocaleString()], ["percent", "% understood", chapter.percent.toLocaleString() + "%"]]) {
            const cell = document.createElement("td"); cell.setAttribute("role", "cell");
            cell.dataset.label = title; cell.dataset.metric = key; cell.textContent = value; row.append(cell);
        }
        body.append(row);
    }
    table.append(caption, head, body);
    return table;
}

async function showProgress() {
    // Fetch on each visit so new answers and changes from another tab are included.
    const report = await api("/api/progress/" + currentClass.id + "/");
    chapterProgressRequest += 1;
    chapterProgress = report;
    $("progressSections").replaceChildren();
    for (const section of report.sections) {
        const card = document.createElement("section"); card.className = "progress-section"; card.dataset.section = section.id;
        const heading = document.createElement("h3"); heading.className = "progress-section-heading";
        const button = document.createElement("button"); button.type = "button"; button.className = "progress-section-toggle";
        button.id = "progress-toggle-" + section.id;
        const panelId = "progress-table-" + section.id;
        button.setAttribute("aria-expanded", "false"); button.setAttribute("aria-controls", panelId);
        const title = document.createElement("span"); title.className = "progress-section-title"; title.textContent = section.name;
        const indicator = document.createElement("span"); indicator.className = "progress-section-indicator"; indicator.textContent = "+"; indicator.setAttribute("aria-hidden", "true");
        const summary = document.createElement("span"); summary.className = "progress-section-summary";
        const count = document.createElement("span"); count.textContent = section.understood.toLocaleString() + " / " + section.total.toLocaleString() + " understood";
        const percent = document.createElement("strong"); percent.className = "section-understood-percent"; percent.textContent = section.percent.toLocaleString() + "% understood";
        summary.append(count, percent);
        const bar = understandingBar(section, section.id);
        // The button's text already announces the section total and percentage.
        bar.setAttribute("aria-hidden", "true");
        button.append(title, indicator, summary, bar); heading.append(button);
        const panel = document.createElement("div"); panel.id = panelId; panel.className = "progress-section-panel"; panel.hidden = true;
        panel.setAttribute("role", "region"); panel.setAttribute("aria-labelledby", button.id);
        panel.append(progressTable(section));
        button.addEventListener("click", () => {
            const open = button.getAttribute("aria-expanded") !== "true";
            button.setAttribute("aria-expanded", String(open)); panel.hidden = !open;
            indicator.textContent = open ? "−" : "+"; card.classList.toggle("is-open", open);
        });
        card.append(heading, panel); $("progressSections").append(card);
    }
    if (!report.sections.length) $("progressSections").textContent = "No questions are available in this class yet.";
    $("progressHeading").textContent = currentClass.name + " — your progress";
    $("breadcrumb").textContent = currentClass.name + " · Your progress";
    showView("progressView"); $("progressHeading").focus({preventScroll: true});
}

function leaveProgress() {
    // Keep the existing setup controls, including the selected chapter and mode.
    $("breadcrumb").textContent = currentClass.name + " question bank";
    renderChapterHints();
    showView("setupView"); $("progressButton").focus({preventScroll: true});
}

function acceptState(state) {
    active = state;
    currentClass = classes.find(bank => bank.id === state.classId);
    if (state.mode === "exam") savedExam = state;
    $("breadcrumb").textContent = currentClass.name + " · " + state.section.id + " · " + (state.mode === "exam" ? "100 random questions" : "Chapter practice");
}

async function startSession() {
    cancelAdvance();
    if (!pendingStart) {
        const mode = selectedMode();
        const replaceId = mode === "exam" && savedExam?.status === "active" ? savedExam.id : null;
        if (replaceId && !window.confirm("Replace your saved " + savedExam.section.id + " exam with a new exam? Your answer history will be kept.")) return;
        pendingStart = {sectionId: setupSection().id, mode, chapterId: mode === "chapter" ? setupChapter().id : null, startKey: crypto.randomUUID(), replaceId};
    }
    const result = await api("/api/attempts/", pendingStart);
    // Keep this idempotency key until the first question successfully loads.
    acceptState(result.attempt);
    await navigateQuestion(active.index);
    pendingStart = null;
}

async function resumeExam() {
    if (!savedExam) return;
    acceptState((await api("/api/attempts/" + savedExam.id + "/")).attempt);
    if (active.status === "complete") await renderResults();
    else await navigateQuestion(active.index);
}

async function quitExam() {
    const exam = active?.mode === "exam" ? active : savedExam;
    if (!exam || exam.status !== "active") return;
    if (!window.confirm("Quit this " + exam.section.id + " exam? You cannot resume this attempt. Your answer history will be kept.")) return;
    await api("/api/attempts/" + exam.id + "/quit/", {});
    savedExam = null;
    document.querySelector('input[value="exam"]').checked = true;
    showSetup(exam.classId, exam.section.id);
}

function updateStats() {
    $("stats").replaceChildren();
    for (const [label, value] of [["Remaining", active.remaining], ["% correct", active.percent + "%"]]) {
        const span = document.createElement("span"), strong = document.createElement("strong");
        span.className = "stat"; span.dataset.stat = label; span.textContent = label + " "; strong.textContent = value;
        span.append(strong); $("stats").append(span);
    }
    $("examProgressRow").hidden = false;
    $("examProgress").max = active.total; $("examProgress").value = active.total - active.remaining;
    $("examProgress").setAttribute("aria-valuetext", (active.total - active.remaining) + " of " + active.total + " answered; " + active.remaining + " remaining");
}

function nextUnansweredIndex() {
    for (let step = 1; step <= active.total; step++) {
        const i = (active.index + step) % active.total;
        if (active.dots[i].status === "unanswered") return i;
    }
    return -1;
}

function renderQuestion() {
    clearTimeout(advanceTimer);
    const q = currentQuestion, exam = active.mode === "exam";
    $("questionText").textContent = q.question;
    $("questionContext").textContent = active.section.name;
    if (currentClass.hasChapters) {
        const span = document.createElement("span"); span.className = "chapter-title"; span.textContent = q.chapter.name;
        $("questionContext").append(" · ", span);
    }
    $("sourceNotice").hidden = !q.notice; $("sourceNotice").textContent = q.notice;
    $("answerButtons").replaceChildren();
    for (const choice of q.choices) {
        const button = document.createElement("button");
        button.type = "button"; button.className = "answer-button" + (choice.preserveSpacing ? " preserve-spacing" : "");
        button.dataset.letter = choice.letter; button.textContent = choice.letter + ". " + choice.text;
        button.disabled = !!q.feedback;
        if (q.feedback) {
            button.setAttribute("aria-pressed", String(choice.letter === q.feedback.selected));
            if (choice.letter === q.feedback.correctAnswer) button.classList.add("correct");
            if (choice.letter === q.feedback.selected && !q.feedback.correct) button.classList.add("wrong");
        }
        button.addEventListener("click", () => run(() => submitAnswer(choice.letter)));
        $("answerButtons").append(button);
    }
    $("feedbackBox").className = "feedback protected-content" + (q.feedback ? q.feedback.correct ? " correct" : " wrong" : "");
    $("feedbackBox").textContent = q.feedback ? q.feedback.correct ? "Correct" : "Correct Answer: " + q.feedback.correctAnswer : "";
    $("practiceControls").hidden = exam; $("examControls").hidden = false;
    $("keyboardHint").textContent = "Keys: A–G to answer · Enter for next. Your first answer is final.";
    const complete = active.status === "complete";
    $("nextButton").textContent = complete ? "View results" : "Next";
    $("nextButton").disabled = !complete && nextUnansweredIndex() === active.index;
    $("quitExamButton").hidden = !exam || complete;
    $("questionGrid").replaceChildren();
    for (const dot of active.dots) {
        const button = document.createElement("button");
        button.type = "button"; button.className = "question-dot " + dot.status;
        button.title = "Question " + (dot.position + 1) + ", " + dot.status;
        button.setAttribute("aria-label", button.title); button.setAttribute("aria-current", String(dot.position === active.index));
        button.addEventListener("click", () => run(() => navigateQuestion(dot.position)));
        $("questionGrid").append(button);
    }
    updateStats();
}

async function navigateQuestion(position) {
    cancelAdvance();
    const result = await api("/api/attempts/" + active.id + "/question/", {position});
    clearQuestion();
    acceptState(result.attempt); currentQuestion = result.question;
    showView("quizView"); renderQuestion();
    $("questionText").focus({preventScroll: true});
}

async function nextQuestion() {
    cancelAdvance();
    if (active.status === "complete") await renderResults();
    else await navigateQuestion(nextUnansweredIndex());
}

async function submitAnswer(letter) {
    if (!currentQuestion || currentQuestion.feedback || !currentQuestion.choices.some(c => c.letter === letter)) return;
    cancelAdvance();
    let result;
    try {
        result = await api("/api/attempts/" + active.id + "/answers/" + currentQuestion.position + "/", {answer: letter});
    } catch (error) {
        // An answer may have committed before a connection was lost. Reconcile
        // before allowing a retry; the server also enforces first-answer-only.
        try { await navigateQuestion(currentQuestion.position); } catch (_) { /* Retry/reload retains the server's first answer. */ }
        throw error;
    }
    acceptState(result.attempt); currentQuestion = result.question; renderQuestion();
    if (active.mode === "chapter" && currentQuestion.feedback.correct && $("autoAdvance").checked) {
        advanceTimer = setTimeout(() => run(nextQuestion), 1250);
    }
}

async function renderResults() {
    const result = await api("/api/attempts/" + active.id + "/results/");
    clearQuestion(); acceptState(result.attempt); showView("resultsView");
    const exam = active.mode === "exam";
    $("resultsHeading").textContent = exam ? active.section.id + " exam results" : active.chapter.name + " — practice results";
    $("resultScore").textContent = active.correct + " / " + active.total;
    $("resultPercent").textContent = active.percent + "% correct";
    $("resultDetail").textContent = active.correct + " correct · " + (active.total - active.correct) + " incorrect";
    $("newExamButton").textContent = exam ? "Practice exam again" : "Practice chapter again";
    $("chapterResults").hidden = !exam || !currentClass.hasChapters; $("chapterResults").open = true;
    $("chapterResultsBody").replaceChildren();
    for (const chapter of active.chapters) {
        const row = document.createElement("tr");
        for (const text of [chapter.name, chapter.total, chapter.correct, Math.round(chapter.correct / chapter.total * 100) + "%"]) {
            const cell = document.createElement("td"); cell.textContent = text; row.append(cell);
        }
        $("chapterResultsBody").append(row);
    }
    $("showCorrectAnswers").checked = false; renderReview();
    $("resultsHeading").focus({preventScroll: true});
}

function renderReview() {
    currentQuestion = null; $("answerReview").replaceChildren();
    const dots = active.dots.filter(dot => $("showCorrectAnswers").checked || dot.status === "wrong");
    $("reviewSummary").textContent = dots.length ? "Select a question to review its answer." : "Every answer was correct. Select Show correct answers to review all questions.";
    for (const dot of dots) {
        const row = document.createElement("div"); row.className = "review-row";
        const button = document.createElement("button"); button.type = "button"; button.className = "review-open secondary";
        const chapter = active.chapters.find(c => c.id === dot.chapterId);
        button.textContent = "Question " + (dot.position + 1) + " · " + (dot.status === "correct" ? "Correct" : "Incorrect") + (currentClass.hasChapters ? " · " + chapter.name : "");
        button.setAttribute("aria-expanded", "false");
        button.addEventListener("click", () => run(async () => {
            if (button.getAttribute("aria-expanded") === "true") {
                row.querySelector(".review-card")?.remove(); button.setAttribute("aria-expanded", "false"); currentQuestion = null; return;
            }
            const result = await api("/api/attempts/" + active.id + "/question/", {position: dot.position});
            $("answerReview").querySelectorAll(".review-card").forEach(card => card.remove());
            $("answerReview").querySelectorAll("button").forEach(b => b.setAttribute("aria-expanded", "false"));
            currentQuestion = result.question;
            const q = currentQuestion, feedback = q.feedback;
            const card = document.createElement("article"); card.className = "review-card " + (feedback.correct ? "correct" : "");
            const prompt = document.createElement("p"); prompt.className = "review-question"; prompt.textContent = q.question;
            const yours = document.createElement("p"), correct = document.createElement("p");
            yours.className = "review-answer " + (feedback.correct ? "correct" : "wrong"); correct.className = "review-answer correct";
            const selected = q.choices.find(c => c.letter === feedback.selected), key = q.choices.find(c => c.letter === feedback.correctAnswer);
            yours.textContent = "Your answer: " + selected.letter + ". " + selected.text;
            correct.textContent = "Correct answer: " + key.letter + ". " + key.text;
            card.append(prompt, yours, correct); row.append(card); button.setAttribute("aria-expanded", "true");
        }));
        row.append(button); $("answerReview").append(row);
    }
}

async function initialize() {
    const result = await api("/api/bootstrap/");
    classes = result.catalog.classes; savedExam = result.savedExam;
    $("classCards").replaceChildren();
    for (const bank of classes) {
        const card = document.createElement("button"); card.type = "button"; card.className = "class-card"; card.dataset.class = bank.id;
        card.setAttribute("aria-label", bank.name + " question bank");
        const count = bank.sections.reduce((n, s) => n + s.count, 0);
        for (const [name, text] of [["class-number", bank.id], ["class-label", bank.name], ["class-detail", bank.sections.length + " exam sections · " + count.toLocaleString() + " questions"]]) {
            const span = document.createElement("span"); span.className = name; span.textContent = text; card.append(span);
        }
        card.addEventListener("click", () => run(() => showSetup(bank.id)));
        $("classCards").append(card);
    }
    $("loadingNotice").hidden = true; showClasses();
}

$("setupForm").addEventListener("submit", event => {event.preventDefault(); run(startSession);});
$("progressButton").addEventListener("click", () => run(showProgress));
document.querySelectorAll('input[name="mode"]').forEach(input => input.addEventListener("change", () => {pendingStart = null; updateSetupSummary();}));
$("resumeButton").addEventListener("click", () => run(resumeExam));
$("quitSavedExamButton").addEventListener("click", () => run(quitExam));
$("quitExamButton").addEventListener("click", () => run(quitExam));
$("nextButton").addEventListener("click", () => run(nextQuestion));
$("homeButton").addEventListener("click", () => run(() => {
    if (currentView === "progressView") leaveProgress();
    else if (currentView === "setupView") showClasses();
    else showSetup(currentClass.id, active.section.id);
}));
$("changeSessionButton").addEventListener("click", () => run(() => showSetup(currentClass.id, active.section.id)));
$("newExamButton").addEventListener("click", () => run(async () => {
    const previous = active;
    showSetup(previous.classId, previous.section.id);
    document.querySelector('input[name="mode"][value="' + previous.mode + '"]').checked = true;
    if (previous.chapter) document.querySelector('input[name="chapter"][value="' + previous.chapter.id + '"]').checked = true;
    updateSetupSummary(); await startSession();
}));
$("showCorrectAnswers").addEventListener("change", renderReview);
$("autoAdvance").addEventListener("change", () => {
    cancelAdvance(); try {localStorage.setItem("steambank_auto_next", String($("autoAdvance").checked));} catch (_) {}
});
try {$("autoAdvance").checked = localStorage.getItem("steambank_auto_next") !== "false";} catch (_) {}

document.addEventListener("click", event => {if (busy) {event.preventDefault(); event.stopImmediatePropagation();}}, true);
document.addEventListener("keydown", event => {
    if (busy || currentView !== "quizView" || !active || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target.closest("input, textarea, select, [contenteditable]")) return;
    if (/^[a-g]$/i.test(event.key)) {event.preventDefault(); run(() => submitAnswer(event.key.toUpperCase()));}
    else if (event.key === "Enter" && !event.target.closest("button, a, summary")) {event.preventDefault(); run(nextQuestion);}
});
for (const eventName of ["copy", "cut", "contextmenu", "dragstart", "selectstart"]) {
    document.addEventListener(eventName, event => {
        const selection = window.getSelection();
        const anchor = selection?.anchorNode?.parentElement;
        if (event.target.closest?.(".protected-content") || anchor?.closest(".protected-content")) event.preventDefault();
    });
}
run(initialize);
