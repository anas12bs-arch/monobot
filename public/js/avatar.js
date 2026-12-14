/*!
 * Monobot Bot Avatar — Cloud geometry, color palette and color handling adapted
 * from https://github.com/DominikScholz/open-bot-avatar at e10afe49d46da8ffcc6545f5d6e8ba1de4ea8c5d.
 * gallery/cloud.json, apps/site/src/studio/look.ts, packages/core/src/color.ts
 *
 * MIT License
 *
 * Copyright (c) 2026 Dominik Scholz
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */

export const palette = [
  '#111111', '#a8693f', '#f2384b', '#ff6a1a', '#f8a01c', '#1fbf68',
  '#14b3a5', '#1f7cf2', '#8b5cf6', '#ec4899', '#7a7a7a'
];

export const shapeNames = ['circle', 'drop', 'cloud', 'square', 'triangle', 'flower', 'pill', 'hex'];

const shapes = {
  circle: ['M50 3a47 47 0 1 1 0 94a47 47 0 1 1 0-94', '', 67, 34, -32],
  drop: ['M44 7Q50 0 56 7C73 29 89 41 89 59A39 38 0 0 1 11 59C11 41 27 29 44 7Z', '', 57, 49, -20],
  cloud: ['M24 76C14 76 9 69 9 61C9 52 15 46 23 45.5C25 33 36 24 49 24C61 24 70 31 73 41C83 41 91 49 91 59C91 69 83 76 74 76Z', 'translate(50 50) rotate(-11) scale(1.16 1.4) translate(-50 -50)', 61, 46, -21],
  square: ['M50 6C87 6 94 13 94 50S87 94 50 94S6 87 6 50S13 6 50 6Z', 'rotate(-13 50 50)', 60, 43, -21],
  triangle: ['M37 16Q50 -1 63 16C75 32 87 55 95 74Q102 93 79 93H21Q-2 93 5 74C13 55 25 32 37 16Z', '', 55, 56, -14],
  flower: ['M32 20C34 -4 66 -4 68 20C89 9 105 36 86 50C105 64 89 91 68 80C66 104 34 104 32 80C11 91 -5 64 14 50C-5 36 11 9 32 20Z', '', 50, 52, 0],
  pill: ['M38 12H62A37 38 0 0 1 62 88H38A37 38 0 0 1 38 12Z', 'rotate(-15 50 50)', 65, 39, -24],
  hex: ['M36 6Q50 -1 64 6L85 18Q94 24 94 36V64Q94 76 85 82L64 94Q50 101 36 94L15 82Q6 76 6 64V36Q6 24 15 18Z', 'rotate(8 50 50)', 60, 41, -16]
};

function isPale(color) {
  let h = color.slice(1);
  if (h.length === 3) h = [...h].map((x) => x + x).join('');
  const [r, g, b] = h.match(/../g).map((x) => parseInt(x, 16) / 255).map((v) =>
    v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.66;
}

export function avatarSvg(agent = {}, size = 40) {
  let seed = 0;
  for (const ch of String(agent.id || agent.name || agent.shape || 'MB')) {
    seed = (seed * 31 + ch.charCodeAt(0)) >>> 0;
  }
  const dim = Math.max(12, Math.min(256, Number(size) || 40));
  const color = typeof agent.color === 'string' && /^#(?:[a-f0-9]{3}|[a-f0-9]{6})$/i.test(agent.color)
    ? agent.color
    : palette[2 + (seed % 8)];
  const [path, transform, x, y, tilt] = Object.hasOwn(shapes, agent.shape) ? shapes[agent.shape] : shapes.circle;
  const light = isPale(color);
  const stroke = light ? '#c9cad3' : 'none';
  const eyeFill = light ? '#141622' : '#ffffff';
  const tf = transform ? ` transform="${transform}"` : '';
  return `<svg class="mb-bot" width="${dim}" height="${dim}" viewBox="-2 -2 104 104" aria-hidden="true" style="display:block;flex-shrink:0">
    <path d="${path}"${tf} fill="${color}" stroke="${stroke}" stroke-width="1.4"/>
    <g transform="translate(${x} ${y}) rotate(${tilt})">
      <g class="mb-eyes" fill="${eyeFill}">
        <rect x="-15" y="-11.5" width="10" height="23" rx="5"/>
        <rect x="5" y="-11.5" width="10" height="23" rx="5"/>
      </g>
    </g>
  </svg>`;
}

export function avatarHtml(agent = {}, size = 40, showStar = false) {
  const star = showStar ? '<span class="mb-star-badge" title="Chief of Staff">★</span>' : '';
  return `<span class="mb-avatar-wrap" style="width:${size}px;height:${size}px">${avatarSvg(agent, size)}${star}</span>`;
}
