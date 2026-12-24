// The shell: one chamber per document, one band per field. The documents that
// need somebody are in the largest chambers, at the opening.
export const TONES = ["#f7dfae", "#c98a4b", "#f0c98a", "#8a4b26"];
export const PER_SHELL = 30;
const PER_TURN = 12, GROWTH = 1.86, RADIUS = 326, CX = 300, CY = 402, STEPS = 6;

export const isOpen = (field) => field.status === "needs_review";
const isDecided = (field) => ["accepted", "edited", "rejected"].includes(field.status);

export function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

const radius = (turn, slots) => RADIUS * GROWTH ** ((turn - slots) / PER_TURN);

// Outline of the part [from, to] (0 = inside, 1 = outside) of a chamber.
function outline(slot, slots, from, to) {
  // The opening always ends at the front, above the foot of the snail.
  const at = (turn, part) => {
    const inner = radius(turn - PER_TURN, slots);
    const r = inner + (radius(turn, slots) - inner) * part;
    const angle = ((turn - slots) / PER_TURN) * 2 * Math.PI + 0.7;
    return `${(CX + r * Math.cos(angle)).toFixed(1)} ${(CY + r * Math.sin(angle)).toFixed(1)}`;
  };
  const inside = [], outside = [];
  for (let step = 0; step <= STEPS; step++) {
    inside.push(at(slot + step / STEPS, from));
    outside.unshift(at(slot + step / STEPS, to));
  }
  return `M${[...inside, ...outside].join("L")}Z`;
}

const BODY = [
  ["path", { d: "M44 640Q120 560 250 578L560 580Q640 574 652 470Q656 430 690 432Q738 440 728 520Q712 652 590 654L70 656Q30 656 44 640Z", fill: "#5f7f8c" }],
  ["path", { d: "M44 640Q200 612 590 632Q690 628 724 540Q712 652 590 654L70 656Q30 656 44 640Z", fill: "#466470" }],
  ["path", { d: "M680 440Q672 380 650 352M704 440Q716 384 738 360", stroke: "#5f7f8c", "stroke-width": 11, "stroke-linecap": "round", fill: "none" }],
  ["circle", { cx: 649, cy: 349, r: 9, fill: "#17303f" }],
  ["circle", { cx: 739, cy: 357, r: 9, fill: "#17303f" }],
];

// `documents` go from the opening to the centre. `label` names a chamber.
export function drawShell(documents, { names, band = null, label = null, onOpen, onHover }) {
  const slots = Math.max(18, documents.length);
  const root = svg("svg", { class: "shell", viewBox: "10 110 745 560" });
  root.append(...BODY.map(([tag, attributes]) => svg(tag, attributes)));
  root.append(svg("circle", { cx: CX, cy: CY, r: radius(0, slots) * 0.99, fill: "#5b2d17" }));
  const chambers = [];
  for (let slot = 0; slot < slots; slot++) {
    const entry = documents[slots - 1 - slot];
    const whole = outline(slot, slots, 0, 1);
    if (!entry) {
      root.append(svg("path", { d: whole, class: "empty" }));
      continue;
    }
    const cells = entry.fields.map((field, index) => svg("path", {
      d: outline(slot, slots, index / entry.fields.length, (index + 1) / entry.fields.length),
      class: `cell${band !== null && band !== field.name ? " dim" : ""}`,
      fill: isOpen(field) ? "#e8432a" : isDecided(field) ? "#ffffff"
        : TONES[Math.max(0, names.indexOf(field.name)) % TONES.length],
    }));
    if (!cells.length) cells.push(svg("path", { d: whole, class: "cell", fill: TONES[0] }));
    const group = svg("g", { class: "chamber", "data-run": entry.run_id }, ...cells,
      svg("path", { d: whole, class: "ring" }));
    chambers.unshift(group);
    root.append(group);
    if (!label) continue;
    group.append(svg("title", {}, label(entry)));
    group.setAttribute("role", "link");
    group.setAttribute("aria-label", label(entry));
    group.setAttribute("tabindex", "-1");
    group.addEventListener("click", () => onOpen(entry));
    group.addEventListener("pointerenter", () => onHover(entry.run_id));
    group.addEventListener("pointerleave", () => onHover(null));
  }
  if (!label) {
    root.setAttribute("aria-hidden", "true");
    return root;
  }
  // One stop for the Tab key, then the arrows follow the spiral.
  chambers[0]?.setAttribute("tabindex", "0");
  root.addEventListener("keydown", (event) => {
    const here = chambers.indexOf(event.target);
    if (here < 0) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onOpen(documents[here]);
      return;
    }
    const move = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    const next = move && chambers[here + move];
    if (!next) return;
    event.preventDefault();
    chambers[here].setAttribute("tabindex", "-1");
    next.setAttribute("tabindex", "0");
    next.focus();
  });
  return root;
}
