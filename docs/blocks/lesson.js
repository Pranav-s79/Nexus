"use strict";

// Without scripting, all steps remain visible in reading order.
for (const figure of document.querySelectorAll(".lesson")) {
    const stages = Array.from(figure.querySelectorAll(".stage"));
    const controls = document.createElement("div");
    controls.className = "steps";
    const previous = document.createElement("button");
    const next = document.createElement("button");
    const position = document.createElement("strong");
    previous.textContent = "← Back";
    controls.append(previous, position, next);
    figure.prepend(controls);
    const scene = figure.querySelector(".scene");
    scene.setAttribute("aria-live", "polite");
    let index = 0;
    function show(step) {
        index = step;
        stages.forEach((stage, i) => { stage.hidden = i !== step; });
        position.textContent = "Step " + (step + 1) + " of " + stages.length;
        previous.disabled = step === 0;
        next.textContent = step === stages.length - 1 ? "Replay ↺" : "Next →";
    }
    previous.addEventListener("click", () => show(index - 1));
    next.addEventListener("click", () => show((index + 1) % stages.length));
    show(0);
}
