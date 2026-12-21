"use strict";

// Show one issue decision. Zero-length shifter requests are outside this example.
const controls = document.querySelector("#placement");
const rows = document.querySelectorAll("#comparison tbody tr");

function updatePlacement() {
    const sizes = Array.from(controls.querySelectorAll("select"), field => Number(field.value));
    const credits = sizes.pop();
    for (const [index, row] of rows.entries()) {
        const lanes = [[], []];
        const waiting = [];
        const order = [];
        for (const [position, size] of sizes.entries()) {
            const name = "ABCD"[position];
            const fits = lanes.filter(lane => lane.length + size <= 4);
            if (!fits.length || order.length === credits) {
                waiting.push(name);
                continue;
            }
            if (index === 1) fits.sort((a, b) => b.length - a.length);
            fits[0].push(...Array(size).fill(name));
            order.push(name);
        }
        lanes.forEach((lane, slot) => {
            row.cells[slot + 1].replaceChildren();
            for (let byte = 0; byte < 4; byte++) {
                const tile = document.createElement("span");
                tile.textContent = lane[byte] ?? "·";
                tile.className = "byte " + (lane[byte] ?? "unused");
                row.cells[slot + 1].append(tile);
            }
        });
        row.cells[3].textContent = String(order.length);
        row.cells[4].textContent = waiting.join(", ") || "—";
    }
}

controls.addEventListener("change", updatePlacement);
controls.querySelector("button").addEventListener("click", () => {
    controls.reset();
    updatePlacement();
});
updatePlacement();
