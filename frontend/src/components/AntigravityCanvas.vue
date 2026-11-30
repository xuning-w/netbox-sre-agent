<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  r: number;
  color: string;
  alpha: number;
}

const canvasRef = ref<HTMLCanvasElement | null>(null);
let rafId = 0;

const PALETTE = [
  "66, 133, 244", // Google Blue
  "99, 102, 241", // Indigo
  "56, 189, 248", // Cyan
  "168, 85, 247", // Violet
];

onMounted(() => {
  const canvas = canvasRef.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  let width = (canvas.width = window.innerWidth);
  let height = (canvas.height = window.innerHeight);

  const mouse = { x: -9999, y: -9999, active: false };
  const count = Math.min(72, Math.max(36, Math.floor((width * height) / 26000)));
  const particles: Particle[] = Array.from({ length: count }, () => ({
    x: Math.random() * width,
    y: Math.random() * height,
    vx: (Math.random() - 0.5) * 0.35,
    vy: (Math.random() - 0.5) * 0.35,
    r: 1.2 + Math.random() * 2.1,
    color: PALETTE[Math.floor(Math.random() * PALETTE.length)],
    alpha: 0.25 + Math.random() * 0.45,
  }));

  const onResize = () => {
    if (!canvas) return;
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
  };
  const onMouseMove = (e: MouseEvent) => {
    mouse.x = e.clientX;
    mouse.y = e.clientY;
    mouse.active = true;
  };
  const onMouseLeave = () => {
    mouse.active = false;
  };

  window.addEventListener("resize", onResize);
  window.addEventListener("mousemove", onMouseMove);
  window.addEventListener("mouseleave", onMouseLeave);

  const tick = () => {
    ctx.clearRect(0, 0, width, height);

    for (let i = 0; i < particles.length; i++) {
      const p = particles[i];

      // Subtle weightless cursor repulsion
      if (mouse.active) {
        const dx = p.x - mouse.x;
        const dy = p.y - mouse.y;
        const dist = Math.hypot(dx, dy);
        if (dist > 0 && dist < 140) {
          const force = ((140 - dist) / 140) * 0.28;
          p.vx += (dx / dist) * force;
          p.vy += (dy / dist) * force;
        }
      }

      // Gentle damping back to orbital drift
      p.vx *= 0.985;
      p.vy *= 0.985;
      if (Math.abs(p.vx) < 0.08) p.vx += (Math.random() - 0.5) * 0.04;
      if (Math.abs(p.vy) < 0.08) p.vy += (Math.random() - 0.5) * 0.04;

      p.x += p.vx;
      p.y += p.vy;

      if (p.x < -10) p.x = width + 10;
      if (p.x > width + 10) p.x = -10;
      if (p.y < -10) p.y = height + 10;
      if (p.y > height + 10) p.y = -10;

      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${p.color}, ${p.alpha})`;
      ctx.fill();

      // Soft tether lines between nearby particles
      for (let j = i + 1; j < particles.length; j++) {
        const q = particles[j];
        const dist = Math.hypot(p.x - q.x, p.y - q.y);
        if (dist < 125) {
          const lineAlpha = (1 - dist / 125) * 0.12;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(q.x, q.y);
          ctx.strokeStyle = `rgba(148, 163, 184, ${lineAlpha})`;
          ctx.lineWidth = 0.7;
          ctx.stroke();
        }
      }
    }

    rafId = requestAnimationFrame(tick);
  };

  rafId = requestAnimationFrame(tick);

  onUnmounted(() => {
    cancelAnimationFrame(rafId);
    window.removeEventListener("resize", onResize);
    window.removeEventListener("mousemove", onMouseMove);
    window.removeEventListener("mouseleave", onMouseLeave);
  });
});
</script>

<template>
  <canvas ref="canvasRef" class="ag-canvas" aria-hidden="true"></canvas>
</template>

<style scoped>
.ag-canvas {
  position: fixed;
  inset: 0;
  z-index: 0;
  pointer-events: none;
}
</style>
