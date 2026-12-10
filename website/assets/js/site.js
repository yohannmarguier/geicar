// EcoSense — shared behaviour: mobile menu + image lightbox.
document.addEventListener('DOMContentLoaded', () => {
  // ----- Mobile menu -----
  const toggle = document.getElementById('menu-toggle');
  const menu = document.getElementById('mobile-menu');
  if (toggle && menu) {
    toggle.addEventListener('click', () => {
      const open = menu.classList.toggle('hidden') === false;
      toggle.setAttribute('aria-expanded', String(open));
      toggle.querySelector('i').className = open ? 'fa-solid fa-xmark' : 'fa-solid fa-bars';
    });
  }

  // ----- Lightbox: any <img data-lightbox> opens full size on click -----
  const images = document.querySelectorAll('img[data-lightbox]');
  if (!images.length) return;

  const box = document.createElement('div');
  box.id = 'lightbox';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  box.innerHTML = '<button type="button" aria-label="Close"><i class="fa-solid fa-xmark"></i></button>' +
                  '<figure><img alt=""><figcaption></figcaption></figure>';
  document.body.appendChild(box);
  const big = box.querySelector('img');
  const caption = box.querySelector('figcaption');

  const close = () => box.classList.remove('open');
  images.forEach(img => img.addEventListener('click', () => {
    big.src = img.currentSrc || img.src;
    big.alt = img.alt;
    caption.textContent = img.dataset.caption || img.alt;
    box.classList.add('open');
  }));
  box.addEventListener('click', e => { if (e.target === box || e.target.closest('button')) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
});
