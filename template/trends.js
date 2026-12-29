// 触屏、指针与键盘共用同一个日期索引。数值与图线均由离线模板生成。
all('.plot').forEach(plot => {
  const ticks = Array.from(plot.querySelectorAll('.tick'));
  const last = ticks.length - 1;
  let index = last;
  plot.setAttribute('role', 'slider');
  plot.setAttribute('aria-label', plot.dataset.label + '日期，左右方向键查看每日数值');
  plot.setAttribute('aria-valuemin', 0);
  plot.setAttribute('aria-valuemax', last);
  plot.tabIndex = 0;
  function pick(n) {
    index = Math.max(0, Math.min(last, n));
    const tick = ticks[index];
    ticks.forEach(t => t.classList.toggle('chosen', t === tick));
    plot.classList.toggle('inspect', index !== last);
    plot.style.setProperty('--at', tick.style.left);
    plot.setAttribute('aria-valuenow', index);
    plot.setAttribute('aria-valuetext', tick.dataset.readout);
    plot.nextElementSibling.textContent = tick.dataset.readout;
  }
  function locate(event) {
    const box = plot.getBoundingClientRect();
    pick(Math.round(last * (event.clientX - box.left) / box.width));
  }
  plot.addEventListener('pointerdown', locate);
  plot.addEventListener('pointermove', locate);
  plot.addEventListener('pointerleave', event => {
    if (event.pointerType === 'mouse') pick(last);
  });
  plot.addEventListener('keydown', event => {
    const pos = {ArrowLeft:index-1, ArrowRight:index+1, ArrowUp:index+1, ArrowDown:index-1, Home:0, End:last};
    if (Object.prototype.hasOwnProperty.call(pos, event.key)) {
      event.preventDefault();
      pick(pos[event.key]);
    }
  });
  pick(last);
});
const bottle = one('#bottle');
if (bottle) {
  const cards = all('.product-view');
  const items = all('.matrix a[data-index]');
  function select(i) {
    bottle.value = String(i);
    cards.forEach((card, j) => { card.hidden = i !== j; });
    items.forEach((item, j) => item.classList.toggle('selected', i === j));
  }
  bottle.addEventListener('change', () => select(Number(bottle.value)));
  items.forEach(a => a.addEventListener('click', () => select(Number(a.dataset.index))));
  select(Number(bottle.value));
  const modeButtons = all('.modes button');
  modeButtons.forEach((btn, index) => btn.addEventListener('click', () => {
    one('.matrix').classList.toggle('values', index === 1);
    modeButtons.forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
  }));
}
