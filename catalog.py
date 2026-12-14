# Catalog of painting services
# Single source of truth for the services offered. Rendered into the
# contact form's <select>, returned by /api/services, and used to validate
# project_type on leads and appointments.
SERVICES = [
    "Interior Painting",
    "Exterior Painting",
    "Commercial Painting",
    "Cabinet Refinishing",
    "Drywall Repair",
    "Deck and Fence Staining",
]

# Portfolio projects shown on /portfolio and returned by /api/portfolio.
# Placeholder portfolio content. Real project photos/descriptions should replace these entries + before/after photos.
# Planned to move into the database.
# Each project has one before/after photo pair. The placeholders reuse one
# photo for both until real before/after shots are available.
PORTFOLIO_PROJECTS = [
    {
        "title": "Example Modern Living Room Refresh",
        "category": "Interior Painting",
        "description": "Warm neutral repaint of an open-concept living and dining area.",
        "before_image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80",
        "after_image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80",
    },
    {
        "title": "Example Craftsman Exterior Repaint",
        "category": "Exterior Painting",
        "description": "Full exterior repaint including trim and siding on a two-story home.",
        "before_image": "https://images.unsplash.com/photo-1523217582562-09d0def993a6?auto=format&fit=crop&w=800&q=80",
        "after_image": "https://images.unsplash.com/photo-1523217582562-09d0def993a6?auto=format&fit=crop&w=800&q=80",
    },
    {
        "title": "Example Kitchen Cabinet Refinish",
        "category": "Cabinet Refinishing",
        "description": "Sprayed and refinished kitchen cabinetry in a satin white finish.",
        "before_image": "https://images.unsplash.com/photo-1556911220-e15b29be8c8f?auto=format&fit=crop&w=800&q=80",
        "after_image": "https://images.unsplash.com/photo-1556911220-e15b29be8c8f?auto=format&fit=crop&w=800&q=80",
    },
    {
        "title": "Example Backyard Deck Staining",
        "category": "Deck and Fence Staining",
        "description": "Cleaned, sanded, and stained a cedar deck for weather protection.",
        "before_image": "https://images.unsplash.com/photo-1591825729269-caeb344f6df2?auto=format&fit=crop&w=800&q=80",
        "after_image": "https://images.unsplash.com/photo-1591825729269-caeb344f6df2?auto=format&fit=crop&w=800&q=80",
    },
]
