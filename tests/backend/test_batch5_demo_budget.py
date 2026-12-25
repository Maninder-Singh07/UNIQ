from src.backend.core.models import StudentProfile, assess_budget
def test_budget_message_explains_modelled_and_basis():
    s=StudentProfile(target_course="Computer Science",degree_level="Master's",intake_session="Fall 2027",budget_per_year_usd=58000, home_country="India", preferred_countries=["USA"])
    a=assess_budget(s, cheapest_actual_usd=59000, cheapest_actual_name="Example University")
    assert "Modelled cost means estimated tuition plus living" in a.message
    assert "per year or total" in a.message
    assert "Germany or the UK" in a.message

def test_total_basis_message_not_halved():
    s=StudentProfile(target_course="Computer Science",degree_level="Master's",intake_session="Fall 2027",home_country="India",preferred_countries=["United Kingdom"],budget_basis="total",total_budget_inr=2500000,budget_per_year_usd=2500000/2/86)
    a=assess_budget(s,cheapest_actual_usd=42000,cheapest_actual_name="Chester",cheapest_verified=True)
    assert "25.0 lakh total" in a.message and "12.5" not in a.message
    assert "Germany" in a.message  # UK already selected, not re-suggested as 'the UK'
    assert "or the UK" not in a.message
