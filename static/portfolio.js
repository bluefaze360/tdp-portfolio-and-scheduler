// Shows one photo at a time; the Before/After buttons (or tapping the photo)
// switch between them. Cards start on the After photo.
function setPhase(card, phase) {
  card.querySelectorAll('.portfolio-photo').forEach((img) => {
    img.hidden = img.dataset.phase !== phase;
  });
  card.querySelectorAll('.photo-toggle button').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.phase === phase));
  });
  card.dataset.phase = phase;
}

function buildCard(project) {
  const card = document.createElement('article');
  card.className = 'portfolio-card';
  card.innerHTML = `
    <div class="portfolio-media">
      <img class="portfolio-photo" data-phase="before" src="${project.before_image}"
           alt="${project.title}, before" loading="lazy" />
      <img class="portfolio-photo" data-phase="after" src="${project.after_image}"
           alt="${project.title}, after" loading="lazy" />
      <div class="photo-toggle" role="group" aria-label="Show before or after photo">
        <button type="button" data-phase="before">Before</button>
        <button type="button" data-phase="after">After</button>
      </div>
    </div>
    <div class="portfolio-card-body">
      <span class="portfolio-tag">${project.category}</span>
      <h4>${project.title}</h4>
      <p>${project.description}</p>
    </div>
  `;

  card.querySelectorAll('.photo-toggle button').forEach((button) => {
    button.addEventListener('click', () => setPhase(card, button.dataset.phase));
  });
  card.querySelectorAll('.portfolio-photo').forEach((img) => {
    img.addEventListener('click', () => {
      setPhase(card, card.dataset.phase === 'after' ? 'before' : 'after');
    });
  });

  setPhase(card, 'after');
  return card;
}

async function loadPortfolio() {
  const grid = document.getElementById('portfolio-grid');
  try {
    const response = await fetch('/api/portfolio');
    if (!response.ok) {
      throw new Error('Could not load portfolio');
    }

    const projects = await response.json();
    grid.innerHTML = '';
    projects.forEach((project) => grid.appendChild(buildCard(project)));
  } catch (error) {
    grid.innerHTML = '<p>Portfolio temporarily unavailable.</p>';
  }
}

document.getElementById('year').textContent = new Date().getFullYear();
loadPortfolio();
