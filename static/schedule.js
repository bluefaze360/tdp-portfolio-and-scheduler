const AVAILABLE_TIMES = ['09:00', '10:00', '11:00', '13:00', '14:00', '15:00', '16:00'];

function formatTime(time) {
  const [hour, minute] = time.split(':').map(Number);
  const period = hour >= 12 ? 'PM' : 'AM';
  const displayHour = ((hour + 11) % 12) + 1;
  return `${displayHour}:${String(minute).padStart(2, '0')} ${period}`;
}

async function refreshAvailableTimes() {
  const dateInput = document.getElementById('appointment-date');
  const timeSelect = document.getElementById('appointment-time');
  const date = dateInput.value;

  if (!date) {
    timeSelect.innerHTML = '<option value="">Select date first</option>';
    return;
  }

  timeSelect.innerHTML = '<option value="">Loading times&hellip;</option>';

  try {
    const utcOffset = new Date(`${date}T12:00:00`).getTimezoneOffset();
    const response = await fetch(
      `/api/schedule?date=${encodeURIComponent(date)}&utc_offset=${utcOffset}`,
    );
    const data = await response.json();
    const booked = new Set(response.ok ? data.booked_times : []);

    const openTimes = AVAILABLE_TIMES.filter((time) => !booked.has(time));
    timeSelect.innerHTML = openTimes.length
      ? '<option value="">Select a time</option>'
      : '<option value="">No times available that day</option>';

    openTimes.forEach((time) => {
      const option = document.createElement('option');
      option.value = time;
      option.textContent = formatTime(time);
      timeSelect.appendChild(option);
    });
  } catch (error) {
    timeSelect.innerHTML = '<option value="">Could not load times</option>';
  }
}

async function submitScheduleForm(event) {
  event.preventDefault();
  const form = event.target;
  const status = document.getElementById('schedule-status');

  const payload = {
    client_name: form.name.value.trim(),
    client_email: form.email.value.trim(),
    client_phone: form.phone.value.trim(),
    address: form.address.value.trim(),
    project_type: form.project_type.value,
    requested_start: new Date(`${form.date.value}T${form.time.value}`).toISOString(),
    notes: form.notes.value.trim(),
  };

  try {
    const response = await fetch('/api/appointments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const data = await response.json();

    if (!response.ok) {
      status.textContent = data.error || 'Could not book appointment.';
      if (response.status === 409) {
        refreshAvailableTimes();
      }
      return;
    }

    status.textContent = 'Appointment request received. We will confirm shortly.';
    form.reset();
    document.getElementById('appointment-time').innerHTML = '<option value="">Select a date first</option>';
  } catch (error) {
    status.textContent = 'Network error. Please try again.';
  }
}

document.getElementById('appointment-date').addEventListener('change', refreshAvailableTimes);
document.getElementById('schedule-form').addEventListener('submit', submitScheduleForm);
document.getElementById('year').textContent = new Date().getFullYear();
