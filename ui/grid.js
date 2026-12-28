"use strict";
// Use pointer capture so a touch drag cannot select text or pan a chart.
// The saved order is also the keyboard and narrow-screen reading order.
window.cwfGrid = function ({ current, edit, move, safely, blockOptions }) {
  const spans = [2, 3, 4, 6],
    names = { 2: "Third", 3: "Half", 4: "Two thirds", 6: "Full" };
  const clamp = (h) => Math.max(180, Math.min(1600, Math.round(h)));
  const size = (b) => b.size || { span: b.width === "half" ? 3 : 6, height: 0 };
  const apply = (el, s) => {
    el.dataset.span = s.span;
    el.style.height = s.height ? s.height + "px" : "";
    el.classList.toggle("fixed", !!s.height);
  };
  function set(b, span, height) {
    b.width = span <= 3 ? "half" : "full";
    if (!height && (span === 3 || span === 6)) delete b.size;
    else b.size = { span, height };
  }
  function controls(i, caption) {
    return `<button type="button" class="block-trash" data-act="removeBlock" data-id="${i}" aria-label="Delete ${caption} block" title="Delete block"></button>`;
  }
  function corner(i, caption) {
    return `<button type="button" class="resizer" data-id="${i}" title="Drag to resize. Use arrows or click for sizes." aria-label="Resize ${caption} block"></button>`;
  }
  function mount(elements, blocks) {
    elements.forEach((el, i) => apply(el, size(blocks[i])));
  }
  let drag = null,
    frame,
    preventClick = null;
  function reset(revert = true) {
    cancelAnimationFrame(frame);
    if (!drag) return;
    if (revert) apply(drag.el, drag.initial);
    drag.tip.remove();
    drag.el.classList.remove("moving", "resizing");
    drag.target?.classList.remove("drop-target");
    document.body.classList.remove("arranging");
    drag = null;
  }
  function locate() {
    const d = drag;
    const rect = d.canvas.getBoundingClientRect();
    const y = Math.min(rect.bottom - 2, Math.max(rect.top + 2, d.y));
    const hit = document.elementFromPoint(d.x, y)?.closest(".view-block");
    if (hit && hit !== d.target) {
      d.target?.classList.remove("drop-target");
      d.target = hit;
      if (hit !== d.el) hit.classList.add("drop-target");
    }
    const idx = +(d.target || d.el).dataset.index;
    d.tip.textContent =
      idx === d.i
        ? "Move block"
        : (idx < d.i ? "Before " : "After ") + d.target.querySelector("strong").textContent;
    const scroll = y < rect.top + 38 ? -11 : y > rect.bottom - 38 ? 11 : 0;
    if (scroll) d.canvas.scrollTop += scroll;
    frame = requestAnimationFrame(locate);
  }
  document.addEventListener("pointerdown", (e) => {
    preventClick = null;
    const grip = e.target.closest(".view-block .handle,.view-block .resizer,.view-block .block-top > strong");
    if (!grip || e.button !== 0 || !e.isPrimary || drag) return;
    const el = grip.closest(".view-block"),
      i = +el.dataset.index;
    const initial = size(current().blocks[i]);
    const tip = document.createElement("div");
    tip.className = "grid-tip";
    const canvas = el.parentElement;
    drag = {
      el,
      i,
      canvas,
      grip,
      pointer: e.pointerId,
      x0: e.clientX,
      y0: e.clientY,
      resize: grip.classList.contains("resizer"),
      initial,
      next: initial,
      tip,
      started: false,
      w: el.offsetWidth,
      h: el.offsetHeight,
    };
    grip.setPointerCapture(e.pointerId);
  });
  document.addEventListener("pointermove", (e) => {
    const d = drag;
    if (!d || e.pointerId !== d.pointer) return;
    const dx = e.clientX - d.x0,
      dy = e.clientY - d.y0;
    if (!d.started && Math.hypot(dx, dy) < 5) return;
    d.x = e.clientX;
    d.y = e.clientY;
    if (!d.started) {
      d.started = true;
      d.el.classList.add(d.resize ? "resizing" : "moving");
      document.body.classList.add("arranging");
      document.body.appendChild(d.tip);
      if (!d.resize) locate();
    }
    if (d.resize) {
      const step = (d.canvas.clientWidth + 10) / 6;
      const span =
        innerWidth <= 950
          ? d.initial.span
          : spans.reduce((a, b) =>
              Math.abs(step * b - (d.w + dx + 14)) < Math.abs(step * a - (d.w + dx + 14)) ? b : a,
            );
      const height = Math.abs(dy) < 8 ? d.initial.height : clamp(d.h + dy);
      d.next = { span, height };
      apply(d.el, d.next);
      d.tip.textContent = (innerWidth <= 950 ? "" : names[span] + " · ") + (height ? height + " px" : "Auto");
    }
    d.tip.style.left = Math.max(6, Math.min(innerWidth - d.tip.offsetWidth - 6, e.clientX + 12)) + "px";
    d.tip.style.top = Math.max(6, Math.min(innerHeight - 40, e.clientY - 42)) + "px";
  });
  document.addEventListener("pointerup", (e) => {
    const d = drag;
    if (!d || e.pointerId !== d.pointer) return;
    if (!d.started) {
      reset();
      return;
    }
    preventClick = d.grip;
    const target = document.elementFromPoint(e.clientX, e.clientY)?.closest(".view-block");
    reset(false);
    if (!d.resize) {
      if (target) safely(() => move(d.i, +target.dataset.index));
    } else if (d.next.span !== d.initial.span || d.next.height !== d.initial.height) {
      safely(async () => {
        try {
          await edit((p) => set(p.blocks[d.i], d.next.span, d.next.height));
        } catch (error) {
          apply(d.el, d.initial);
          throw error;
        }
      });
    }
  });
  document.addEventListener(
    "click",
    (e) => {
      if (e.detail && preventClick) {
        const consume = preventClick.contains(e.target);
        preventClick = null;
        if (consume) {
          e.preventDefault();
          e.stopImmediatePropagation();
          return;
        }
      }
      const corner = e.target.closest(".view-block .resizer");
      if (corner) blockOptions(+corner.dataset.id);
    },
    true,
  );
  document.addEventListener("pointercancel", () => reset());
  window.addEventListener("blur", () => reset());
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && drag) {
      preventClick = drag.grip;
      reset();
      return;
    }
    const grip = e.target.closest(".view-block .handle,.view-block .resizer");
    if (!grip || !e.key.startsWith("Arrow")) return;
    e.preventDefault();
    const i = +grip.dataset.id,
      dir = ["ArrowDown", "ArrowRight"].includes(e.key) ? 1 : -1;
    const resize = grip.classList.contains("resizer");
    const vertical = ["ArrowDown", "ArrowUp"].includes(e.key);
    const el = grip.closest(".view-block");
    const next = resize ? i : i + dir;
    safely(async () => {
      if (resize) {
        const { span, height } = size(current().blocks[i]);
        const cols = vertical ? span : spans[spans.indexOf(span) + dir];
        if (!cols) return;
        await edit((p) => set(p.blocks[i], cols, vertical ? clamp(el.offsetHeight + 32 * dir) : height));
      } else await move(i, next);
      document.querySelector(`[data-index="${next}"] ${resize ? ".resizer" : ".handle"}`)?.focus();
    });
  });
  return { mount, reset, size, set, controls, corner };
};
