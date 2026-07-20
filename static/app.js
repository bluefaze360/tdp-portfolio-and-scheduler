async function loadServices() {
  const serviceList = document.getElementById('service-list');
  try {
    const response = await fetch('/api/services');
    if (!response.ok) {
      throw new Error('Could not load services');
    }

    const services = await response.json();
    services.forEach((service) => {
      const item = document.createElement('li');
      item.textContent = service;
      serviceList.appendChild(item);
    });
  } catch (error) {
    serviceList.innerHTML = '<li>Services are temporarily unavailable.</li>';
  }
}

async function submitContactForm(event) {
  event.preventDefault();
  const form = event.target;
  const status = document.getElementById('form-status');

  const payload = {
    name: form.name.value.trim(),
    email: form.email.value.trim(),
    phone: form.phone.value.trim(),
    project_type: form.project_type.value,
    message: form.message.value.trim(),
  };

  try {
    const response = await fetch('/api/contact', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const data = await response.json();

    if (!response.ok) {
      status.textContent = data.error || 'Could not submit request.';
      return;
    }

    status.textContent = data.message;
    form.reset();
  } catch (error) {
    status.textContent = 'Network error. Please try again.';
  }
}

document.getElementById('contact-form').addEventListener('submit', submitContactForm);
document.getElementById('year').textContent = new Date().getFullYear();
loadServices();
