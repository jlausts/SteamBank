"use strict";

const catalog = JSON.parse(document.getElementById("bankData").textContent);
const $ = id => document.getElementById(id);
const classes = catalog.classes;
const questionMap = new Map(classes.flatMap(bank => bank.sections.flatMap(section => section.chapters.flatMap(chapter => chapter.questions))).map(question => [question.id, question]));
const PROGRESS_KEY = "steambank_practice_v2";
const EXAM_KEY = "steambank_exam_v2_" + catalog.edition;
let currentClass = null;
let active = null;
let currentQuestion = null;
let advanceTimer = null;
let currentView = "classView";
const progress = loadProgress();
let savedExam = loadExam();

function allQuestions(section) {
    return section.chapters.flatMap(chapter => chapter.questions);
}

function findSection(classId, sectionId) {
    return classes.find(bank => bank.id === classId)?.sections.find(section => section.id === sectionId);
}

function shuffled(items, random = Math.random) {
    const result = [...items];
    for (let i = result.length - 1; i > 0; i--) {
        const j = Math.floor(random() * (i + 1));
        [result[i], result[j]] = [result[j], result[i]];
    }
    return result;
}

function makeExam(section, size = 100, random = Math.random) {
    // Draw from the least represented chapters, allowing a one-question
    // variation before each draw. Exhausted chapters drop out; their remaining
    // allocation naturally goes to the others. No source question is repeated.
    const pools = section.chapters.map(chapter => ({
        items: shuffled(chapter.questions.filter(question => question.examEligible), random),
        selected: [],
    }));
    const used = new Set();
    let drawn = 0;
    while (drawn < size) {
        for (const pool of pools) {
            while (pool.items.length && used.has(pool.items[pool.items.length - 1].fingerprint)) pool.items.pop();
        }
        const available = pools.filter(pool => pool.items.length);
        if (!available.length) throw new Error("This section does not have enough distinct questions for a 100-question exam.");
        const minimum = Math.min(...available.map(pool => pool.selected.length));
        const candidates = available.filter(pool => pool.selected.length <= minimum + 1);
        const pool = candidates[Math.floor(random() * candidates.length)];
        const question = pool.items.pop();
        used.add(question.fingerprint);
        pool.selected.push(question);
        drawn += 1;
    }
    // Keep each chapter together in section order, with random order within it.
    return pools.flatMap(pool => shuffled(pool.selected, random));
}

function storageWarning(message) {
    $("storageNotice").textContent = message;
    $("storageNotice").hidden = false;
}

function loadProgress() {
    const clean = Object.create(null);
    try {
        const raw = localStorage.getItem(PROGRESS_KEY);
        if (!raw) return clean;
        const saved = JSON.parse(raw);
        if (!saved || saved.version !== 2 || !saved.questions || typeof saved.questions !== "object") throw new Error("Invalid progress");
        if (typeof saved.autoAdvance === "boolean") $("autoAdvance").checked = saved.autoAdvance;
        for (const [id, record] of Object.entries(saved.questions)) {
            if (!record || typeof record !== "object") continue;
            if (![record.attempts, record.correct, record.wrong].every(n => Number.isSafeInteger(n) && n >= 0)) continue;
            if (record.attempts === 0 || record.attempts !== record.correct + record.wrong) continue;
            if (typeof record.learned !== "boolean" || typeof record.missed !== "boolean" || record.learned === record.missed) continue;
            if ((record.learned && !record.correct) || (record.missed && !record.wrong)) continue;
            // Keep records from other class editions sharing this browser origin.
            clean[id] = { attempts: record.attempts, correct: record.correct, wrong: record.wrong, learned: record.learned, missed: record.missed };
            const question = questionMap.get(id);
            if (typeof record.answer === "string" && /^[A-G]$/.test(record.answer) && (!question || (question.choices.some(choice => choice.letter === record.answer) && (record.answer === question.answer) === record.learned))) {
                clean[id].answer = record.answer;
            }
        }
    } catch (error) {
        storageWarning("Saved practice progress could not be loaded. You can still use this session.");
    }
    return clean;
}

function saveProgress() {
    try {
        localStorage.setItem(PROGRESS_KEY, JSON.stringify({ version: 2, autoAdvance: $("autoAdvance").checked, questions: progress }));
    } catch (error) {
        storageWarning("Your browser could not save progress. Keep this page open to retain this session.");
    }
}

function loadExam() {
    try {
        const raw = localStorage.getItem(EXAM_KEY);
        if (!raw) return null;
        const saved = JSON.parse(raw);
        const section = saved && findSection(saved.classId, saved.sectionId);
        if (!section || saved.version !== 2 || !Array.isArray(saved.questionIds) || saved.questionIds.length !== 100) throw new Error("Invalid exam");
        const eligible = new Map(allQuestions(section).filter(question => question.examEligible).map(question => [question.id, question]));
        if (new Set(saved.questionIds).size !== 100 || saved.questionIds.some(id => !eligible.has(id))) throw new Error("Exam questions changed");
        if (new Set(saved.questionIds.map(id => eligible.get(id).fingerprint)).size !== 100) throw new Error("Duplicate exam content");
        if (!saved.answers || typeof saved.answers !== "object" || typeof saved.submitted !== "boolean") throw new Error("Invalid answers");
        const answers = Object.create(null);
        for (const id of saved.questionIds) {
            if (eligible.get(id).choices.some(choice => choice.letter === saved.answers[id])) answers[id] = saved.answers[id];
        }
        return { ...saved, answers, submitted: saved.submitted || Object.keys(answers).length === saved.questionIds.length, index: Number.isInteger(saved.index) ? Math.max(0, Math.min(99, saved.index)) : 0 };
    } catch (error) {
        storageWarning("The saved exam could not be restored. Start a new exam when you are ready.");
        return null;
    }
}

function saveExam() {
    if (!active || active.mode !== "exam") return;
    savedExam = {
        version: 2, classId: active.classId, sectionId: active.section.id,
        questionIds: active.questions.map(question => question.id),
        answers: { ...active.answers }, index: active.index, submitted: active.submitted,
    };
    try {
        localStorage.setItem(EXAM_KEY, JSON.stringify(savedExam));
    } catch (error) {
        storageWarning("Your browser could not save this exam. Keep this page open to retain your answers.");
    }
}

function cancelAdvance() {
    clearTimeout(advanceTimer);
    advanceTimer = null;
}

function showView(id) {
    cancelAdvance();
    currentView = id;
    for (const view of ["classView", "setupView", "quizView", "resultsView"]) $(view).hidden = view !== id;
    $("sessionStats").hidden = id !== "quizView";
    $("homeButton").hidden = id === "classView" || (id === "setupView" && classes.length === 1);
    $("homeButton").textContent = id === "setupView" ? "Question banks" : "New session";
    updateResume();
    window.scrollTo({ top: 0, behavior: "instant" });
}

function updateResume() {
    const visible = savedExam && ["classView", "setupView"].includes(currentView) && (!currentClass || currentClass.id === savedExam.classId);
    $("resumeCard").hidden = !visible;
    $("quitSavedExamButton").hidden = !visible || savedExam.submitted;
    if (!visible) return;
    $("resumeTitle").textContent = savedExam.sectionId + (savedExam.submitted ? " exam results" : " exam in progress");
    $("resumeDetail").textContent = Object.keys(savedExam.answers).length + " of 100 questions answered";
    $("resumeButton").textContent = savedExam.submitted ? "View results" : "Resume exam";
}

function showClasses() {
    active = null;
    currentQuestion = null;
    currentClass = null;
    $("breadcrumb").textContent = "Power engineering practice and section exams";
    showView("classView");
    $("classHeading").focus({ preventScroll: true });
}

function setupSection() {
    const selected = document.querySelector('input[name="section"]:checked');
    return currentClass.sections.find(section => section.id === selected.value);
}

function selectedMode() {
    return document.querySelector('input[name="mode"]:checked').value;
}

function renderSelectionOptions(containerId, name, items, selectedId, onChange) {
    $(containerId).replaceChildren();
    for (const item of items) {
        const label = document.createElement("label");
        label.className = "selection-option";
        const input = document.createElement("input");
        input.type = "radio";
        input.name = name;
        input.value = item.id;
        input.checked = item.id === selectedId;
        input.addEventListener("change", onChange);
        const title = document.createElement("strong");
        title.textContent = item.name;
        const detail = document.createElement("span");
        detail.className = "selection-detail";
        detail.textContent = item.count.toLocaleString() + " questions";
        label.append(input, title, detail);
        $(containerId).appendChild(label);
    }
}

function setupChapter() {
    const selected = document.querySelector('input[name="chapter"]:checked');
    return setupSection().chapters.find(chapter => chapter.id === selected.value);
}

function updateChapters() {
    const chapters = setupSection().chapters;
    renderSelectionOptions("chapterOptions", "chapter", chapters.map(chapter => ({ ...chapter, count: chapter.questions.length })), chapters[0].id, updateSetupSummary);
    updateSetupSummary();
}

function practiceStats(questions) {
    const answered = questions.filter(question => progress[question.id]?.attempts > 0);
    const correct = answered.filter(question => progress[question.id].learned).length;
    return { total: questions.length, remaining: questions.length - answered.length, percent: answered.length ? Math.round(correct / answered.length * 100) : 0 };
}

function updateSetupSummary() {
    const section = setupSection();
    const mode = selectedMode();
    $("chapterField").hidden = mode !== "chapter";
    $("chapterField").disabled = mode !== "chapter";
    $("startButton").textContent = mode === "exam" ? "Start 100 random questions" : "Start chapter";
    const headline = document.createElement("p");
    const detail = document.createElement("p");
    detail.className = "detail";
    if (mode === "exam") {
        headline.textContent = "100 random questions from " + section.id + ". Your percentage updates as you answer.";
        detail.textContent = currentClass.hasChapters
            ? "A roughly equal mix from all " + section.chapters.length + " chapters, grouped by chapter with questions shuffled within each group. Short chapters contribute what they can."
            : "A random selection from this part. The 4th Class banks are not divided into chapters.";
    } else {
        headline.textContent = setupChapter().questions.length.toLocaleString() + " questions";
        detail.textContent = "Start fresh with all questions in this chapter, in a random order.";
    }
    $("setupSummary").replaceChildren(headline, detail);
}

function showSetup(classId, sectionId = null) {
    active = null;
    currentQuestion = null;
    currentClass = classes.find(bank => bank.id === classId);
    $("setupHeading").textContent = currentClass.name + " — set up your session";
    $("breadcrumb").textContent = currentClass.name + " question bank";
    const sections = currentClass.sections;
    const selectedId = sections.some(section => section.id === sectionId) ? sectionId : sections[0].id;
    renderSelectionOptions("sectionOptions", "section", sections.map(section => ({ ...section, count: allQuestions(section).length })), selectedId, updateChapters);
    $("chapterModeCard").hidden = !currentClass.hasChapters;
    document.querySelector('input[value="chapter"]').disabled = !currentClass.hasChapters;
    if (!currentClass.hasChapters && selectedMode() === "chapter") document.querySelector('input[value="exam"]').checked = true;
    updateChapters();
    showView("setupView");
    $("setupHeading").focus({ preventScroll: true });
}

function makeChapterSession(section, chapter) {
    for (const question of chapter.questions) delete progress[question.id];
    saveProgress();
    return { mode: "chapter", classId: currentClass.id, section, chapter, questions: shuffled(chapter.questions), index: 0, answered: false };
}

function startSession() {
    cancelAdvance();
    const section = setupSection();
    const mode = selectedMode();
    if (mode === "exam") {
        if (savedExam && !savedExam.submitted && !window.confirm("Replace your saved " + savedExam.sectionId + " exam with a new exam?")) return;
        let questions;
        try {
            questions = makeExam(section);
        } catch (error) {
            $("setupSummary").textContent = error.message;
            return;
        }
        active = { mode, classId: currentClass.id, section, questions, answers: Object.create(null), index: 0, submitted: false };
        saveExam();
    } else {
        active = makeChapterSession(section, setupChapter());
    }
    currentQuestion = null;
    $("breadcrumb").textContent = currentClass.name + " · " + section.id + " · " + (mode === "exam" ? "100 random questions" : "Chapter practice");
    showView("quizView");
    renderQuestion(true);
}

function resumeExam() {
    if (!savedExam) return;
    currentClass = classes.find(bank => bank.id === savedExam.classId);
    active = { mode: "exam", classId: currentClass.id, section: findSection(savedExam.classId, savedExam.sectionId), questions: savedExam.questionIds.map(id => questionMap.get(id)), answers: { ...savedExam.answers }, index: savedExam.index, submitted: savedExam.submitted };
    $("breadcrumb").textContent = currentClass.name + " · " + active.section.id + " · 100 random questions";
    if (active.submitted) renderResults();
    else {
        showView("quizView");
        renderQuestion(true);
    }
}

function quitExam() {
    if (!savedExam || savedExam.submitted) return;
    const { classId, sectionId } = savedExam;
    if (!window.confirm("Quit this " + sectionId + " exam? Your answers in this attempt will be discarded.")) return;
    try {
        localStorage.removeItem(EXAM_KEY);
    } catch (error) {
        storageWarning("The exam was closed, but your browser could not remove its saved copy. It may appear again after a reload.");
    }
    savedExam = null;
    document.querySelector('input[value="exam"]').checked = true;
    showSetup(classId, sectionId);
}

function updateStats() {
    let summary;
    if (active.mode === "exam") {
        const score = scoreSession(active);
        const answered = active.questions.length - score.unanswered;
        summary = { total: active.questions.length, remaining: score.unanswered, percent: answered ? Math.round(score.correct / answered * 100) : 0 };
    } else {
        summary = practiceStats(active.questions);
    }
    const stats = [["Remaining", summary.remaining], ["% correct", summary.percent + "%"]];
    $("stats").replaceChildren();
    for (const [label, value] of stats) {
        const item = document.createElement("span");
        item.className = "stat";
        item.dataset.stat = label;
        item.textContent = label + " ";
        const strong = document.createElement("strong");
        strong.textContent = value.toLocaleString();
        item.appendChild(strong);
        $("stats").appendChild(item);
    }
    $("examProgressRow").hidden = false;
    const completed = summary.total - summary.remaining;
    $("examProgress").max = summary.total;
    $("examProgress").value = completed;
    $("examProgress").setAttribute("aria-valuetext", completed + " of " + summary.total + " answered; " + summary.remaining + " remaining");
}

function questionStatus(question, session = active) {
    if (session.mode === "exam") {
        const answer = session.answers[question.id];
        return !answer ? "unanswered" : answer === question.answer ? "correct" : "wrong";
    }
    const record = progress[question.id];
    return !(record?.attempts > 0) ? "unanswered" : record.learned ? "correct" : "wrong";
}

function selectedAnswer(question) {
    if (active.mode === "exam") return active.answers[question.id];
    const record = progress[question.id];
    // Older practice records stored the outcome but not the chosen letter.
    return record?.answer || (record?.learned ? question.answer : null);
}

function renderQuestion(moveFocus = false) {
    cancelAdvance();
    const exam = active.mode === "exam";
    currentQuestion = active.questions[active.index];
    active.answered = questionStatus(currentQuestion) !== "unanswered";
    $("answerButtons").replaceChildren();
    $("feedbackBox").className = "feedback";
    $("feedbackBox").textContent = "";
    $("sourceNotice").hidden = true;
    $("nextButton").textContent = "Next";
    $("practiceControls").hidden = exam;
    $("examControls").hidden = false;
    $("keyboardHint").textContent = "Keys: A–G to answer · Enter for next." + (exam ? " Your first answer is final." : " Answered questions will not repeat.");
    updateStats();
    const chapter = active.section.chapters.find(item => item.id === currentQuestion.chapterId);
    $("questionText").textContent = currentQuestion.question;
    $("questionContext").textContent = active.section.name;
    if (currentClass.hasChapters) {
        const title = document.createElement("span");
        title.className = "chapter-title";
        title.textContent = chapter.name;
        $("questionContext").append(" · ", title);
    }
    if (currentQuestion.notice) {
        $("sourceNotice").textContent = currentQuestion.notice;
        $("sourceNotice").hidden = false;
    }
    for (const choice of currentQuestion.choices) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "answer-button" + (choice.preserveSpacing ? " preserve-spacing" : "");
        button.dataset.letter = choice.letter;
        button.textContent = choice.letter + ". " + choice.text;
        button.addEventListener("click", () => submitAnswer(choice.letter));
        $("answerButtons").appendChild(button);
    }
    if (active.answered) showAnswerFeedback(selectedAnswer(currentQuestion));
    renderNavigator();
    updateNextButton();
    if (moveFocus) {
        $("questionText").focus({ preventScroll: true });
        const header = document.querySelector("header");
        const offset = getComputedStyle(header).position === "sticky" ? header.offsetHeight : 0;
        const top = $("quizView").getBoundingClientRect().top + window.scrollY - offset - 12;
        window.scrollTo({ top: Math.max(0, top), behavior: "instant" });
    }
}

function renderNavigator() {
    $("questionGrid").replaceChildren();
    active.questions.forEach((question, index) => {
        const button = document.createElement("button");
        const state = questionStatus(question);
        button.type = "button";
        button.className = "question-dot " + state;
        button.title = "Question " + (index + 1) + ", " + state;
        button.setAttribute("aria-label", button.title);
        button.setAttribute("aria-current", String(index === active.index));
        button.addEventListener("click", () => navigateQuestion(index));
        $("questionGrid").appendChild(button);
    });
}

function navigateQuestion(index) {
    if (!active) return;
    if (!Number.isInteger(index) || index < 0 || index >= active.questions.length) return;
    active.index = index;
    if (active.mode === "exam") saveExam();
    renderQuestion(true);
}

function nextUnansweredIndex() {
    for (let step = 1; step <= active.questions.length; step++) {
        const index = (active.index + step) % active.questions.length;
        if (questionStatus(active.questions[index]) === "unanswered") return index;
    }
    return -1;
}

function updateNextButton() {
    const index = nextUnansweredIndex();
    const complete = active.mode === "exam" ? active.submitted : index < 0;
    $("nextButton").textContent = complete ? "View results" : "Next";
    $("nextButton").disabled = !complete && index === active.index;
    $("quitExamButton").hidden = active.mode !== "exam" || complete;
}

function nextQuestion() {
    if (!active) return;
    const index = nextUnansweredIndex();
    if (active.submitted || index < 0) renderResults();
    else navigateQuestion(index);
}

function showAnswerFeedback(letter) {
    const correct = letter === currentQuestion.answer;
    for (const button of $("answerButtons").children) {
        button.disabled = true;
        button.setAttribute("aria-pressed", String(button.dataset.letter === letter));
        if (button.dataset.letter === currentQuestion.answer) button.classList.add("correct");
        if (button.dataset.letter === letter && !correct) button.classList.add("wrong");
    }
    $("feedbackBox").className = "feedback " + (correct ? "correct" : "wrong");
    $("feedbackBox").textContent = correct ? "Correct" : "Correct Answer: " + currentQuestion.answer;
}

function submitAnswer(letter) {
    if (!active || !currentQuestion || !currentQuestion.choices.some(choice => choice.letter === letter)) return;
    if (active.mode === "exam") {
        // Keep the guard in the state transition as well as disabling buttons:
        // keyboard events, queued clicks and restored sessions cannot rescore it.
        if (active.submitted || active.answers[currentQuestion.id]) return;
        active.answers[currentQuestion.id] = letter;
        active.answered = true;
        active.submitted = active.questions.every(question => Boolean(active.answers[question.id]));
        showAnswerFeedback(letter);
        saveExam();
        updateStats();
        renderNavigator();
        updateNextButton();
        return;
    }
    if (active.answered || questionStatus(currentQuestion) !== "unanswered") return;
    active.answered = true;
    const correct = letter === currentQuestion.answer;
    const record = progress[currentQuestion.id] || { attempts: 0, correct: 0, wrong: 0, learned: false, missed: false };
    record.attempts += 1;
    record[correct ? "correct" : "wrong"] += 1;
    record.learned = correct;
    record.missed = !correct;
    record.answer = letter;
    progress[currentQuestion.id] = record;
    showAnswerFeedback(letter);
    saveProgress();
    updateStats();
    renderNavigator();
    updateNextButton();
    if (correct && $("autoAdvance").checked) advanceTimer = setTimeout(nextQuestion, 1250);
}

function scoreSession(session) {
    let correct = 0;
    let unanswered = 0;
    for (const question of session.questions) {
        const state = questionStatus(question, session);
        if (state === "unanswered") unanswered += 1;
        else if (state === "correct") correct += 1;
    }
    return { correct, unanswered, wrong: session.questions.length - correct - unanswered };
}

function renderResults() {
    const exam = active.mode === "exam";
    const score = scoreSession(active);
    showView("resultsView");
    $("resultsHeading").textContent = exam ? active.section.id + " exam results" : active.chapter.name + " — practice results";
    $("resultScore").textContent = score.correct + " / " + active.questions.length;
    $("resultPercent").textContent = Math.round(score.correct / active.questions.length * 100) + "% correct";
    $("resultDetail").textContent = score.correct + " correct · " + score.wrong + " incorrect · " + score.unanswered + " unanswered";
    $("newExamButton").textContent = exam ? "Practice exam again" : "Practice chapter again";
    $("chapterResults").hidden = !exam || !currentClass.hasChapters;
    $("chapterResults").open = true;
    $("chapterResultsBody").replaceChildren();
    for (const chapter of exam ? active.section.chapters : []) {
        const questions = active.questions.filter(question => question.chapterId === chapter.id);
        const correct = questions.filter(question => questionStatus(question) === "correct").length;
        const percent = questions.length ? Math.round(correct / questions.length * 100) + "%" : "—";
        const row = document.createElement("tr");
        for (const value of [chapter.name, questions.length, correct, percent]) {
            const cell = document.createElement("td");
            cell.textContent = value;
            row.appendChild(cell);
        }
        $("chapterResultsBody").appendChild(row);
    }
    $("showCorrectAnswers").checked = false;
    renderReview();
    $("resultsHeading").focus({ preventScroll: true });
}

function renderReview() {
    const showCorrectAnswers = $("showCorrectAnswers").checked;
    $("answerReview").replaceChildren();
    let shown = 0;
    active.questions.forEach((question, index) => {
        const state = questionStatus(question);
        const correct = state === "correct";
        if (!showCorrectAnswers && correct) return;
        shown += 1;
        const chapter = active.section.chapters.find(item => item.id === question.chapterId);
        const card = document.createElement("article");
        card.className = "review-card" + (correct ? " correct" : "");
        const meta = document.createElement("p");
        meta.className = "review-meta";
        meta.textContent = "Question " + (index + 1) + (currentClass.hasChapters ? " · " + chapter.name : "");
        const prompt = document.createElement("p");
        prompt.className = "review-question";
        prompt.textContent = question.question;
        const yours = document.createElement("p");
        yours.className = "review-answer " + (correct ? "correct" : "wrong");
        const selected = question.choices.find(choice => choice.letter === selectedAnswer(question));
        yours.textContent = "Your answer: " + (selected ? selected.letter + ". " + selected.text : state === "unanswered" ? "Unanswered" : "Not saved in this older practice session.");
        const answer = document.createElement("p");
        answer.className = "review-answer correct";
        const key = question.choices.find(choice => choice.letter === question.answer);
        answer.textContent = "Correct answer: " + key.letter + ". " + key.text;
        card.append(meta, prompt, yours, answer);
        $("answerReview").appendChild(card);
    });
    $("reviewSummary").textContent = shown ? "Showing " + shown + " question" + (shown === 1 ? "" : "s") + "." : "Every answer was correct. Select Show correct answers to review all questions.";
}

function restartChapter() {
    active = makeChapterSession(active.section, active.chapter);
    currentQuestion = null;
    showView("quizView");
    renderQuestion(true);
}

$("setupForm").addEventListener("submit", event => { event.preventDefault(); startSession(); });
document.querySelectorAll('input[name="mode"]').forEach(input => input.addEventListener("change", updateSetupSummary));
$("resumeButton").addEventListener("click", resumeExam);
$("quitSavedExamButton").addEventListener("click", quitExam);
$("homeButton").addEventListener("click", () => {
    if (currentView === "setupView") showClasses();
    else showSetup(currentClass.id, active.section.id);
});
$("changeSessionButton").addEventListener("click", () => showSetup(currentClass.id, active.section.id));
$("newExamButton").addEventListener("click", () => {
    if (active.mode === "chapter") {
        restartChapter();
        return;
    }
    const sectionId = active.section.id;
    showSetup(currentClass.id, sectionId);
    document.querySelector('input[value="exam"]').checked = true;
    startSession();
});
$("nextButton").addEventListener("click", nextQuestion);
$("quitExamButton").addEventListener("click", quitExam);
$("showCorrectAnswers").addEventListener("change", renderReview);
$("autoAdvance").addEventListener("change", () => { cancelAdvance(); saveProgress(); });
document.addEventListener("keydown", event => {
    if (currentView !== "quizView" || !active || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target.closest("input, select, textarea, [contenteditable]")) return;
    if (/^[a-g]$/i.test(event.key)) {
        event.preventDefault();
        submitAnswer(event.key.toUpperCase());
    } else if (event.key === "Enter" && !event.target.closest("button, a, summary")) {
        event.preventDefault();
        nextQuestion();
    }
});

$("appHeading").textContent = classes.length === 1 ? catalog.title : "SteamBank";
for (const bank of classes) {
    const count = bank.sections.reduce((total, section) => total + allQuestions(section).length, 0);
    const card = document.createElement("button");
    card.type = "button";
    card.className = "class-card";
    card.dataset.class = bank.id;
    card.setAttribute("aria-label", bank.name + " question bank");
    for (const [className, text] of [["class-number", bank.id], ["class-label", bank.name], ["class-detail", bank.sections.length + " exam sections · " + count.toLocaleString() + " questions"]]) {
        const span = document.createElement("span");
        span.className = className;
        span.textContent = text;
        card.appendChild(span);
    }
    card.addEventListener("click", () => showSetup(bank.id));
    $("classCards").appendChild(card);
}
if (classes.length === 1) showSetup(classes[0].id);
else showClasses();
