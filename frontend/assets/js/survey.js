async function startSurvey() {
  await I18n.init();
  const form = document.querySelector("#survey-form");
  const list = document.querySelector("#countries");
  const status = document.querySelector("#status");
  const submit = document.querySelector("#submit");
  let maxSelections = 5;

  setStatus("idle", I18n.t("status_idle"));

  try {
    const payload = await Api.getCountries();
    maxSelections = payload.max_selections || 5;
    renderCountries(list, payload.countries || []);
  } catch (error) {
    setStatus("failed", I18n.t("status_failed"));
    submit.disabled = true;
    return;
  }

  form.addEventListener("change", () => updateDisabled(list, maxSelections));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const selected = selectedCodes(list);
    if (selected.length < 1 || selected.length > maxSelections) {
      setStatus("invalid", I18n.t("status_invalid"));
      return;
    }
    submit.disabled = true;
    try {
      const accepted = await Api.submitVote(selected, I18n.currentQueryParams());
      setStatus("pending", I18n.t("status_pending"));
      await pollStatus(accepted.receipt_id, status);
    } catch (error) {
      setStatus("failed", I18n.t("status_failed"));
    } finally {
      submit.disabled = false;
      form.reset();
      updateDisabled(list, maxSelections);
    }
  });
}

function renderCountries(list, countries) {
  list.replaceChildren();
  countries.forEach((country) => {
    const id = `country-${country.code}`;
    const label = document.createElement("label");
    label.setAttribute("for", id);
    const input = document.createElement("input");
    input.type = "checkbox";
    input.id = id;
    input.name = "country";
    input.value = country.code;
    const text = document.createElement("span");
    text.textContent = I18n.countryName(country.code);
    label.append(input, text);
    list.append(label);
  });
}

function selectedCodes(list) {
  return [...list.querySelectorAll("input:checked")].map((input) => input.value);
}

function updateDisabled(list, maxSelections) {
  const selected = selectedCodes(list);
  list.querySelectorAll("input[type=checkbox]").forEach((input) => {
    input.disabled = !input.checked && selected.length >= maxSelections;
  });
}

function setStatus(state, message) {
  const status = document.querySelector("#status");
  status.dataset.state = state;
  status.textContent = message;
}

async function pollStatus(receiptId) {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    await wait(500);
    try {
      const result = await Api.getVoteStatus(receiptId);
      if (result.status === "committed") {
        setStatus("committed", I18n.t("status_committed", { id: result.submission_id }));
        return;
      }
      if (result.status === "failed") {
        setStatus("failed", I18n.t("status_failed"));
        return;
      }
    } catch (_error) {
      // Keep the pending message until timeout.
    }
  }
  setStatus("unknown", I18n.t("status_unknown"));
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

startSurvey();
