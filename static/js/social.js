document.querySelectorAll('.like-button').forEach((button) => {
  button.addEventListener('click', async () => {
    const response = await fetch(`/post/${button.dataset.post}/like`, {
      method: 'POST',
      headers: {'X-Requested-With': 'XMLHttpRequest'}
    });
    if (!response.ok) return;
    const data = await response.json();
    button.classList.toggle('liked', data.liked);
    button.querySelector('span').textContent = data.count;
  });
});

const composer = document.querySelector('.composer textarea');
const charCount = document.getElementById('charCount');
if (composer && charCount) {
  composer.addEventListener('input', () => {
    charCount.textContent = `${composer.value.length} / 5000`;
  });
}
