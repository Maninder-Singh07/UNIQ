from src.backend.core.models import StudentProfile, assess_budget
def test_budget_message_explains_modelled_and_basis():
    s=StudentProfile(target_course="Computer Science",degree_level="Master's",intake_session="Fall 2027",budget_per_year_usd=58000, home_country="India", preferred_countries=["USA"])
    a=assess_budget(s, cheapest_actual_usd=59000, cheapest_actual_name="Example University")
    assert "Modelled cost means estimated tuition plus living" in a.message
    assert "per year or total" in a.message
    assert "Germany or the UK" in a.message
