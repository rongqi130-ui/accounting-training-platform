const frame = document.getElementById('frame');
function fitDesk() {
  const scale = Math.min(Math.max(1, innerWidth / 720), innerHeight / 266);
  frame.style.setProperty('--z', scale);
}
fitDesk();
window.addEventListener('resize', fitDesk);

const main = document.querySelector('main');
main.addEventListener('submit', event => {
  const name = event.target.dataset.room;
  if (name && !window.confirm('确定对“' + name + '”执行“' + event.submitter.textContent + '”吗？')) {
    event.preventDefault();
  }
});
const classBar = main.querySelector('.cd .cm-bar');
if (classBar) {
  const updateOffset = () => main.style.setProperty('--class-bar-height', classBar.offsetHeight + 'px');
  updateOffset();
  new ResizeObserver(updateOffset).observe(classBar);
}
