// The shell: one chamber per document, one band per field. The documents that
// need somebody are in the largest chambers, at the opening.
export const TONES = ["#0a2a7a", "#3f8bf5", "#1450c4", "#7cc4ff"];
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

// The mascot of the README, drawn around the shell.
const PEACH = "#f8bb78", SHADE = "#e69a50", INK = "#0b0b12";
const line = (d, width, stroke = INK) => ["path", { d, stroke, "stroke-width": width, "stroke-linecap": "round", fill: "none" }];
const BODY = [
  ["path", { d: "M44 640Q120 560 250 578L540 580Q628 574 640 480Q650 420 690 420Q744 424 740 510Q722 652 590 654L70 656Q30 656 44 640Z", fill: PEACH }],
  ["path", { d: "M44 640Q200 616 590 634Q690 630 734 540Q712 652 590 654L70 656Q30 656 44 640Z", fill: SHADE }],
  line("M676 400Q678 350 664 318M712 404Q716 360 730 340", 17, PEACH),
  ["circle", { cx: 661, cy: 304, r: 25, fill: PEACH }],
  ["circle", { cx: 729, cy: 330, r: 20, fill: PEACH }],
  ["circle", { cx: 692, cy: 442, r: 57, fill: PEACH }],
];
const AWAKE = [
  ["ellipse", { cx: 684, cy: 442, rx: 17, ry: 20, fill: "#fff" }],
  ["ellipse", { cx: 726, cy: 440, rx: 13, ry: 18, fill: "#fff" }],
  ["circle", { cx: 688, cy: 444, r: 12, fill: "#25130f" }],
  ["circle", { cx: 728, cy: 442, r: 10, fill: "#25130f" }],
  ["circle", { cx: 692, cy: 439, r: 4, fill: "#fff" }],
  ["circle", { cx: 731, cy: 437, r: 3.5, fill: "#fff" }],
  line("M666 418Q682 407 698 416M716 413Q727 408 737 416", 5),
  line("M700 474Q712 482 724 472", 4),
];
const HAPPY = [
  line("M668 446Q684 426 702 442M716 440Q727 426 740 438", 6),
  line("M694 466Q712 484 730 464", 4),
];

// `documents` go from the opening to the centre. `label` names a chamber.
export function drawShell(documents, { names, happy = false, band = null, label = null, onOpen, onHover }) {
  const slots = Math.max(18, documents.length);
  const root = svg("svg", { class: "shell", viewBox: "10 110 750 560" });
  const face = happy ? HAPPY : AWAKE;
  root.append(...[...BODY, ...face].map(([tag, attributes]) => svg(tag, attributes)));
  root.append(svg("circle", { cx: CX, cy: CY, r: radius(0, slots) * 0.99, fill: "#04143f" }));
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
