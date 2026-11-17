async function loadPortfolio() {
  const grid = document.getElementById('portfolio-grid');
  try {
    const response = await fetch('/api/portfolio');
    if (!response.ok) {
      throw new Error('Could not load portfolio');
    }

    const projects = await response.json();
    grid.innerHTML = '';
    projects.forEach((project) => {
      const card = document.createElement('article');
      card.className = 'portfolio-card';
      card.innerHTML = `
        <img src="${project.image}" alt="${project.title}" loading="lazy" />
        <div class="portfolio-card-body">
          <span class="portfolio-tag">${project.category}</span>
          <h4>${project.title}</h4>
          <p>${project.description}</p>
        </div>
      `;
      grid.appendChild(card);
    });
  } catch (error) {
    grid.innerHTML = '<p>Portfolio is temporarily unavailable.</p>';
  }
}

document.getElementById('year').textContent = new Date().getFullYear();
loadPortfolio();
