"use strict";

(() => {
  const workspace = document.querySelector("#workspace");
  const notice = document.querySelector("#notice");
  const liveNav = document.querySelector("#trial-nav");
  const historyNav = document.querySelector("#history-nav");
  const demoNav = document.querySelector("#demo-nav");
  const exitNav = document.querySelector("#exit-nav");
  const logoutNav = document.querySelector("#logout-nav");
  const accountEmail = document.querySelector("#account-email");
  const accountInitial = document.querySelector("#account-initial");
  const historyLabel = document.querySelector("#history-label");
  let state = { phase: "empty", participants: [] };
  let view = "live";
  let selectedId = null;
  let busy = false;
  let dirty = false;
  let signInRequired = false;
  let poll = null;
  let disposeDashboard = null;

  function closeDashboard() {
    disposeDashboard?.();
    disposeDashboard = null;
  }

  function announce(message = "", error = false) {
    notice.textContent = message;
    if (error && signInRequired) {
      const signIn = document.createElement("a");
      signIn.href = "/auth/login";
      signIn.target = "_blank";
      signIn.rel = "noopener";
      signIn.textContent = "Sign in again";
      notice.append(" ", signIn);
    }
    notice.hidden = !message;
    notice.classList.toggle("en-error", error);
    notice.setAttribute("role", error ? "alert" : "status");
  }

  async function api(path, body) {
    const options = { cache: "no-store", credentials: "same-origin" };
    if (body !== undefined) {
      options.method = "POST";
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    signInRequired = response.status === 401;
    if (signInRequired) throw new Error("Your session has ended. Sign in in a new tab, then retry here.");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(payload?.error || payload?.message || `Request failed (HTTP ${response.status}).`);
    }
    if (!payload) throw new Error("The app returned an unreadable response. Reload to reconnect.");
    return payload;
  }

  async function perform(action) {
    if (busy) return;
    busy = true;
    document.body.classList.add("en-busy");
    workspace.setAttribute("aria-busy", "true");
    try {
      await action();
    } catch (error) {
      announce(error.message || "The request could not be completed.", true);
    } finally {
      busy = false;
      workspace.removeAttribute("aria-busy");
      document.body.classList.remove("en-busy");
    }
  }

  function heading(title, text) {
    const hero = document.createElement("section");
    hero.className = "en-hero";
    const h1 = document.createElement("h1");
    h1.textContent = title;
    const description = document.createElement("p");
    description.textContent = text;
    hero.append(h1, description);
    return hero;
  }

  function resourcePanel() {
    return `<section class="en-card en-section">
      <h2>Investigation materials</h2>
      <p>Give each participant their instructions and the full SSH log. Use a separate session for each independent run.</p>
      <div class="en-resource">
        <div class="en-actions">
          <a class="en-link-button" href="/instructions.txt" download="Master AI Instructions.txt">AI instructions</a>
          <a class="en-link-button" href="/human-instructions.txt" download="Human Participant Instructions.txt">Human instructions</a>
        </div>
        <a class="en-link-button" href="/dataset" download="SSH.log">Download the full log</a>
      </div>
    </section>`;
  }

  function isBlind(phase) {
    return ["open", "grading", "locked"].includes(phase);
  }

  function updateNav() {
    const hosted = Boolean(state.profile);
    const blindTrial = isBlind(state.phase);
    historyNav.hidden = !hosted && blindTrial;
    historyNav.classList.toggle("en-profile-nav", hosted);
    historyLabel.textContent = hosted ? "My profile" : "Past trials";
    demoNav.hidden = blindTrial;
    exitNav.hidden = hosted;
    logoutNav.hidden = !hosted;
    exitNav.disabled = state.phase === "grading";
    accountEmail.textContent = state.profile?.email || "";
    accountEmail.hidden = !accountEmail.textContent;
    accountInitial.hidden = !hosted;
    accountInitial.textContent = accountEmail.textContent.charAt(0).toUpperCase();
    for (const [button, active] of [[liveNav, view === "live"], [historyNav, view === "history"], [demoNav, view === "demo"]]) {
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
  }

  function confirmDiscard() {
    return !dirty || window.confirm("Discard the changes in this submission form?");
  }

  function renderSetup() {
    workspace.innerHTML = `<div class="en-grid">
      <form id="setup-form" class="en-form en-card">
        <h2>Participants</h2>
        <div class="en-field"><label for="human-kind">Human participant</label>
          <select id="human-kind" name="human"><option value="none" selected>No human participant</option>
          <option value="human">Human-operated</option></select></div>
        <div class="en-field"><label for="ai-count">Number of independent AI runs</label>
          <input id="ai-count" name="ai_count" type="number" min="0" step="1" value="2" required></div>
        <button class="en-button en-primary" id="create-trial" type="submit">Continue</button>
      </form>${resourcePanel()}</div>`;
    workspace.prepend(heading("Set up a trial", "Each participant writes a Python program to count failed SSH logins and identify which addresses they came from."));
    document.querySelector("#setup-form").onsubmit = (event) => {
      event.preventDefault();
      const choices = new FormData(event.currentTarget);
      perform(async () => {
        const count = Number(choices.get("ai_count"));
        const human = choices.get("human");
        if (!Number.isSafeInteger(count) || count < 0 || (count === 0 && human === "none")) {
          throw new Error("Include a human participant or choose at least one AI run.");
        }
        const trial = await api("/api/new", { ai_count: count, human });
        selectedId = null;
        await renderLive(trial);
        announce("Trial created. Select a participant to add their two files.");
      });
    };
  }

  function rosterButton(person) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "en-participant";
    button.dataset.participantId = person.id;
    button.setAttribute("aria-pressed", String(person.id === selectedId));
    const label = document.createElement("span");
    label.textContent = person.label;
    const status = document.createElement("span");
    status.className = "en-status" + (person.submitted ? " en-done" : "");
    status.textContent = person.submitted ? "Saved" : "Waiting";
    button.append(label, status);
    button.onclick = () => {
      if (busy || selectedId === person.id || !confirmDiscard()) return;
      selectedId = person.id;
      dirty = false;
      announce();
      renderSubmissions();
    };
    return button;
  }

  function readUpload(input, textarea) {
    input.onchange = () => {
      const file = input.files[0];
      if (!file) return;
      perform(async () => {
        const text = await file.text();
        if (!textarea.isConnected) return;
        textarea.value = text;
        textarea.dispatchEvent(new Event("input", {bubbles: true}));
        dirty = true;
      });
    };
  }

  function renderSubmissions() {
    const people = state.participants;
    const current = people.find(p => p.id === selectedId) || people.find(p => !p.submitted) || people[0];
    if (!current) throw new Error("No participant slots were returned for this trial.");
    selectedId = current.id;
    const saved = people.filter(p => p.submitted).length;
    workspace.innerHTML = `<div class="en-subgrid">
      <div class="en-stack">
        <section class="en-card"><h2>Participants</h2><p class="en-help" id="saved-total"></p>
          <div class="en-roster" id="participant-list" aria-label="Choose participant"></div>
          <hr class="en-sep"><div class="en-actions"><button class="en-button en-primary" id="grade-trial">Lock and grade</button>
          <button class="en-button en-danger" id="clear-inputs">Clear inputs</button>
          <button class="en-button" id="reset-open">Archive trial</button></div></section>
        ${resourcePanel()}
      </div>
      <form id="submission-form" class="en-card en-form">
        <h2 id="participant-title"></h2><p class="en-help" id="participant-hint"></p><hr class="en-sep">
        <div class="en-row">
          <div class="en-field"><label for="participant-label">Participant label</label><input id="participant-label" name="label" required></div>
          <div class="en-field"><label for="work-seconds">Time spent solving (seconds)</label>
            <input id="work-seconds" name="work_seconds" type="number" min="0" step="any" placeholder="Unreported" aria-describedby="time-help">
            <p class="en-help" id="time-help"></p></div>
        </div>
        <div class="en-field"><label for="method-file">Methodology file</label>
          <input type="file" id="method-file" accept=".txt,text/plain">
          <label for="methodology">Methodology text</label>
          <textarea id="methodology" name="methodology" rows="4" required placeholder="Upload methodology.txt above or paste it here."></textarea>
        </div>
        <div class="en-field"><label for="code-file">Python file</label>
          <input type="file" id="code-file" accept=".py,text/x-python,text/plain">
          <label for="solution">Python code</label>
          <textarea class="en-code" id="solution" name="code" rows="7" required spellcheck="false" autocapitalize="off" placeholder="Upload solution.py above or paste it here."></textarea>
        </div>
        <button class="en-button en-primary" type="submit" id="save-submission"></button>
      </form>
    </div>`;
    workspace.prepend(heading("Collect submissions", "Save each participant’s two files. Once everyone has submitted, lock the trial to grade their code."));
    document.querySelector("#saved-total").textContent = `${saved} of ${people.length} submissions saved`;
    document.querySelector("#participant-list").replaceChildren(...people.map(rosterButton));
    document.querySelector("#participant-title").textContent = current.label;
    document.querySelector("#participant-hint").textContent = current.submitted
      ? "This slot already has a submission. To replace it before grading, provide both files again."
      : "Upload each file or paste its contents below.";
    const form = document.querySelector("#submission-form");
    form.elements.label.value = current.label;
    form.elements.work_seconds.value = current.work_seconds ?? "";
    document.querySelector("#time-help").textContent = current.kind === "human"
      ? "Enter the time spent preparing both files. Leave blank if unknown."
      : "Enter the seconds the AI reported in its final chat reply. Leave blank if it could not report a time.";
    document.querySelector("#save-submission").textContent = current.submitted ? "Replace submission" : "Save submission";
    document.querySelector("#reset-open").onclick = archiveTrial;
    const gradeButton = document.querySelector("#grade-trial");
    gradeButton.disabled = saved !== people.length || !saved;
    gradeButton.onclick = () => perform(async () => {
      if (!confirmDiscard() || !confirm("Lock all saved submissions and grade them? They cannot be changed after locking.")) return;
      await api("/api/grade", {});
      dirty = false;
      await loadLive();
    });
    const clear = document.querySelector("#clear-inputs");
    clear.disabled = saved === 0;
    clear.onclick = () => perform(async () => {
      if (!confirm("Clear all saved submissions and discard the contents of this form? The participant slots will remain.")) return;
      await api("/api/clear", {});
      selectedId = null;
      await loadLive();
      announce("The trial inputs were cleared.");
    });
    form.oninput = () => { dirty = true; };
    readUpload(document.querySelector("#method-file"), form.elements.methodology);
    readUpload(document.querySelector("#code-file"), form.elements.code);
    form.onsubmit = (event) => {
      event.preventDefault();
      perform(async () => {
        if (current.submitted && !confirm(`Replace the saved submission for ${current.label}?`)) return;
        const seconds = form.elements.work_seconds.value;
        const body = {
          id: current.id, label: form.elements.label.value.trim(),
          methodology: form.elements.methodology.value, code: form.elements.code.value,
          work_seconds: seconds === "" ? null : Number(seconds),
        };
        if (!body.label || !body.methodology.trim() || !body.code.trim()) throw new Error("Enter a participant label and provide both files.");
        if (body.work_seconds !== null && (!Number.isFinite(body.work_seconds) || body.work_seconds < 0)) throw new Error("Enter a nonnegative number of seconds, or leave the time blank.");
        await api("/api/submit", body);
        selectedId = null;
        dirty = false;
        await loadLive();
        announce(`Saved the submission for ${body.label}.`);
      });
    };
  }

  function schedulePoll() {
    clearTimeout(poll);
    if (view !== "live" || state.phase !== "grading") return;
    const trialId = state.id;
    poll = setTimeout(async () => {
      if (busy) return schedulePoll();
      await perform(async () => {
        try {
          if (state.profile) {
            const advance = async () => {
              const current = await api("/api/state");
              if (current.id === trialId && current.phase === "grading") {
                await api("/api/grade-step", {trial_id: trialId});
              }
            };
            if (navigator.locks) await navigator.locks.request(`nevron-grade-${trialId}`, advance);
            else await advance();
          }
          await loadLive();
        } catch (error) {
          const resume = document.querySelector("#resume-grading");
          if (resume) resume.hidden = false;
          else schedulePoll();
          throw error;
        }
      });
    }, 1800);
  }

  function renderGrading() {
    workspace.replaceChildren(heading("Grading submissions", state.message || "The trial is locked. This page will show the results when grading finishes."));
    const status = document.createElement("p");
    status.className = "en-help";
    status.setAttribute("role", "status");
    status.textContent = state.profile
      ? "Keep this tab open to grade the remaining submissions. Reopen Current trial to continue after a break."
      : "You can reload this page while the grader is running.";
    workspace.append(status);
    if (state.profile) {
      const resume = document.createElement("button");
      resume.id = "resume-grading";
      resume.className = "en-button";
      resume.textContent = "Resume grading";
      resume.hidden = true;
      resume.onclick = () => perform(loadLive);
      workspace.append(resume);
    }
    schedulePoll();
  }

  function renderLocked() {
    workspace.innerHTML = `<section class="en-card en-section">
      <h2>Grading interrupted</h2><p id="lock-message"></p>
      <div class="en-actions"><button id="retry-grade" class="en-button en-primary">Retry grading</button>
      <button id="archive-locked" class="en-button">Archive trial</button></div>
      </section>`;
    workspace.prepend(heading("Trial locked", "All original submissions are preserved. Retry the grader or archive this trial."));
    document.querySelector("#lock-message").textContent = state.message || "The grading service stopped before completing this trial.";
    document.querySelector("#retry-grade").onclick = () => perform(async () => {
      await api("/api/grade", {});
      await loadLive();
    });
    document.querySelector("#archive-locked").onclick = archiveTrial;
  }

  function currentTrialButton() {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "en-button en-primary";
    const labels = {empty: "Set up a trial", grading: "Continue grading", graded: "View current results"};
    button.textContent = labels[state.phase] || "Return to current trial";
    button.onclick = () => perform(loadLive);
    return button;
  }

  function profileCard() {
    const card = document.createElement("section");
    card.className = "en-card en-profile-card";
    const account = document.createElement("div");
    const label = document.createElement("h2");
    label.textContent = "Signed in as";
    const email = document.createElement("p");
    email.textContent = state.profile.email;
    account.append(label, email);
    card.append(account, currentTrialButton());
    return card;
  }

  async function loadHistory(fresh) {
    // Another tab may have started a blind trial since this view was last opened.
    fresh ??= await api("/api/state");
    const blindTrial = isBlind(fresh.phase);
    if (blindTrial && !fresh.profile) return renderLive(fresh);
    clearTimeout(poll);
    closeDashboard();
    state = fresh;
    view = "history";
    dirty = false;
    updateNav();
    announce();
    const hosted = Boolean(state.profile);
    workspace.replaceChildren(hosted
      ? heading("My profile", "Manage your current trial and revisit the results saved to your account.")
      : heading("Past trials", "Reopen a completed trial to see its submissions, grades and charts."));
    if (hosted) {
      const recent = document.createElement("h2");
      recent.className = "en-history-heading";
      recent.textContent = "Completed trials";
      workspace.append(profileCard(), recent);
    }
    if (blindTrial) {
      const message = document.createElement("p");
      message.className = "en-card en-history-message";
      message.textContent = state.phase === "grading"
        ? "Return to your trial to continue grading. Your completed trials will be available here when grading finishes."
        : "Past results are hidden while your current trial is blind. They will appear here after grading or after you archive the unfinished trial.";
      workspace.append(message);
      return;
    }
    let trials;
    try {
      ({trials} = await api("/api/history"));
    } catch (error) {
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "en-button";
      retry.textContent = "Reload completed trials";
      retry.onclick = () => perform(loadHistory);
      workspace.append(retry);
      throw error;
    }
    if (!trials.length) {
      const empty = document.createElement("div");
      empty.className = "en-card en-history-message";
      const message = document.createElement("p");
      message.textContent = "Your first completed trial will appear here after grading, with its submissions, charts and scores.";
      empty.append(message);
      if (!hosted) empty.append(currentTrialButton());
      workspace.append(empty);
      return;
    }
    const dates = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
    const list = document.createElement("ul");
    list.className = "en-history";
    for (const trial of trials) {
      const item = document.createElement("li");
      const summary = document.createElement("div");
      const title = document.createElement(hosted ? "h3" : "h2");
      title.textContent = "Trial " + trial.id + (trial.active ? " (current)" : "");
      const when = document.createElement("p");
      const timestamps = [];
      for (const [label, value] of [["Started", trial.created_at], ["Completed", trial.completed_at]]) {
        if (value) timestamps.push(label + " " + dates.format(new Date(value)));
      }
      when.textContent = timestamps.join(" · ") || "Date unavailable for this earlier trial.";
      const roster = document.createElement("p");
      const human = trial.human_count + (trial.human_count === 1 ? " human" : " humans");
      const ai = trial.ai_count + (trial.ai_count === 1 ? " AI run" : " AI runs");
      roster.textContent = [trial.human_count && human, trial.ai_count && ai].filter(Boolean).join(" · ");
      summary.append(title, when, roster);
      const open = document.createElement("button");
      open.type = "button";
      open.className = "en-button";
      open.textContent = "View results";
      open.setAttribute("aria-label", "View results for trial " + trial.id);
      open.onclick = () => perform(async () => {
        const results = await api(`/api/history/${trial.id}/results`);
        renderResults(results, "normal", trial.id);
      });
      item.append(summary, open);
      list.append(item);
    }
    workspace.append(list);
  }

  function renderResults(bundle, mode, historyId = null) {
    const demo = mode === "demo";
    const audit = mode === "audit";
    closeDashboard();
    workspace.innerHTML = `<div class="en-outcome-toolbar" id="result-toolbar"></div>
      <div id="result-content"></div>`;
    workspace.prepend(heading(
      historyId !== null ? `Trial ${historyId} · ${audit ? "Reference audit" : "Results"}`
        : demo ? "Test-run results" : audit ? "Reference audit" : "Trial results",
      demo ? "Inspect the packaged test submissions, their scores, and their reported values."
        : audit ? "Compare the answer key with each graded submission."
        : "Inspect each submission and compare its reported results with another participant or the AI average."
    ));
    const bar = document.querySelector("#result-toolbar");
    if (demo) {
      bar.innerHTML = '<button id="back-live" class="en-button">Back to current trial</button>';
      document.querySelector("#back-live").onclick = () => perform(loadLive);
      if (state.phase === "empty") {
        const replay = document.createElement("button");
        replay.type = "button";
        replay.id = "regrade-demo";
        replay.className = "en-button en-primary";
        replay.textContent = "Regrade these submissions";
        replay.onclick = () => perform(async () => {
          await api("/api/replay", {});
          selectedId = null;
          await loadLive();
        });
        bar.append(replay);
      }
    } else {
      bar.innerHTML = `<button id="audit-action" class="en-button"></button>
        <a class="en-link-button" href="/trial_times.csv" download="trial_times.csv">Download trial times</a>
        <button id="result-action" class="en-button"></button>`;
      const base = historyId === null ? "/api" : `/api/history/${historyId}`;
      const auditButton = document.querySelector("#audit-action");
      auditButton.textContent = audit ? "Close audit" : "Open audit";
      auditButton.onclick = () => perform(async () => {
        if (audit) renderResults(await api(base + "/results"), "normal", historyId);
        else renderResults(await api(base + "/audit", {}), "audit", historyId);
        announce();
      });
      const action = document.querySelector("#result-action");
      if (historyId === null) {
        action.id = "reset-action";
        action.textContent = "Archive trial";
        action.onclick = archiveTrial;
      } else {
        const csv = bar.querySelector("a[download]");
        csv.href = base + "/times.csv";
        csv.download = `trial-${historyId}-times.csv`;
        action.textContent = state.profile ? "Back to my profile" : "Back to past trials";
        action.onclick = () => perform(loadHistory);
      }
    }
    if (typeof window.showResults !== "function") throw new Error("The comparison dashboard could not load. Reload this page.");
    disposeDashboard = window.showResults(document.querySelector("#result-content"), bundle);
  }

  function archiveTrial() {
    return perform(async () => {
      const prompt = state.phase === "graded"
        ? "Archive this trial and return to setup? You can reopen its results later."
        : "Archive this unfinished trial and return to setup? Only completed trials appear in your history. Unsaved edits will be discarded.";
      if (!confirm(prompt)) return;
      await api("/api/reset", {});
      selectedId = null;
      await loadLive();
      announce("The trial was archived.");
    });
  }

  async function loadLive() {
    await renderLive(await api("/api/state"));
  }

  async function renderLive(fresh) {
    clearTimeout(poll);
    if (fresh.phase !== "graded") closeDashboard();
    state = fresh;
    view = "live";
    dirty = false;
    updateNav();
    announce();
    if (state.phase === "empty") renderSetup();
    else if (state.phase === "open") renderSubmissions();
    else if (state.phase === "grading") renderGrading();
    else if (state.phase === "locked") renderLocked();
    else if (state.phase === "graded") {
      renderResults(await api("/api/results"), "normal");
    } else throw new Error("The app returned an unknown trial state. Reload to reconnect.");
  }

  function goLive(event) {
    event.preventDefault();
    if (!busy && confirmDiscard()) perform(loadLive);
  }

  document.querySelector("#home-link").onclick = goLive;
  liveNav.onclick = goLive;
  historyNav.onclick = () => {
    if (!busy && !historyNav.hidden && confirmDiscard()) perform(loadHistory);
  };
  exitNav.onclick = () => perform(async () => {
    if (state.phase === "grading" || !confirmDiscard() || !confirm("Exit Elementary Nevron? The saved trial will be available when you reopen it.")) return;
    await api("/api/exit", {});
    clearTimeout(poll);
    dirty = false;
    announce();
    closeDashboard();
    workspace.replaceChildren(heading("Session closed", "You can close this browser tab. Reopen Elementary Nevron to return to the saved trial."));
    liveNav.disabled = historyNav.disabled = demoNav.disabled = exitNav.disabled = true;
    document.querySelector("#home-link").onclick = event => event.preventDefault();
  });
  demoNav.onclick = () => perform(async () => {
    if (isBlind(state.phase) || !confirmDiscard()) return;
    try {
      const demo = await api("/api/demo");
      if (!Array.isArray(demo.participants)) throw new Error("No packaged test results are available.");
      view = "demo";
      updateNav();
      announce();
      renderResults(demo, "demo");
    } catch (error) {
      announce(error.message || "No packaged test results are available.", true);
    }
  });
  window.addEventListener("beforeunload", (event) => {
    if (dirty) { event.preventDefault(); event.returnValue = ""; }
  });
  perform(async () => {
    const fresh = await api("/api/state");
    if (fresh.profile && !isBlind(fresh.phase)) await loadHistory(fresh);
    else await renderLive(fresh);
  });
})();
