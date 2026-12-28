from dataclasses import replace
from decimal import Decimal

import pytest
import sympy as sp

from astrosolver.db.repository import Equation, Variable
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.math_engine.calculator import calculate
from astrosolver.math_engine.equation_solver import solve_for_variable
from astrosolver.math_engine.expression_parser import (
    EquationDefinition,
    VariableDefinition,
    load_equation_definition,
    parse_equation,
)
from astrosolver.math_engine.precision import (
    count_significant_figures,
    round_to_significant_figures,
)
from astrosolver.math_engine.unit_engine import (
    check_compatible_units,
    convert_quantity,
    parse_quantity,
    validate_equation_dimensions,
)


@pytest.fixture
def connection():
    database = connect(":memory:")
    initialize(database)
    report = load_seed_directory(database, "data/seed")
    assert not report.rolled_back, report.invalid_records
    try:
        yield database
    finally:
        database.close()


def _definition(
    expression: str,
    variables: tuple[VariableDefinition, ...],
    *,
    equation_id: int = 900,
    name: str = "test equation",
) -> EquationDefinition:
    equation = Equation(
        equation_id=equation_id,
        concept_id=1,
        primary_source_id=1,
        primary_source_page=None,
        primary_source_chapter=None,
        primary_source_section=None,
        name=name,
        formula=expression,
        description=None,
        expression=expression,
    )
    records = tuple(
        Variable(
            variable_id=index,
            equation_id=equation_id,
            constant_id=None,
            symbol=variable.symbol,
            name=variable.name,
            description=None,
            unit=variable.unit,
            role=variable.role,
            can_be_unknown=int(variable.can_be_unknown),
        )
        for index, variable in enumerate(variables, start=1)
    )
    return replace(
        parse_equation(equation, records),
        assumptions="Test assumptions.",
        verification_status="partially_verified",
        source_citations=("Test source",),
    )


def test_restricted_expression_parser_and_symbolic_solver():
    equation = Equation(
        equation_id=1,
        concept_id=1,
        primary_source_id=1,
        primary_source_page=None,
        primary_source_chapter=None,
        primary_source_section=None,
        name="speed relation",
        formula="v = d / t",
        description=None,
        expression="v - d/t",
    )
    variables = (
        Variable(1, 1, None, "v", "speed", None, "meter/second"),
        Variable(2, 1, None, "d", "distance", None, "meter"),
        Variable(3, 1, None, "t", "time", None, "second"),
    )
    parsed = parse_equation(equation, variables)
    result = solve_for_variable(parsed, "d")
    assert result.status == "unique"
    assert sp.simplify(result.solutions[0] - sp.Symbol("t") * sp.Symbol("v")) == 0

    for expression in (
        "__import__('os')",
        "v.real",
        "lambda d: d",
        "v + unknown",
        "v +",
    ):
        malicious = Equation(
            equation_id=2,
            concept_id=1,
            primary_source_id=1,
            primary_source_page=None,
            primary_source_chapter=None,
            primary_source_section=None,
            name="unsafe",
            formula=expression,
            description=None,
            expression=expression,
        )
        with pytest.raises(ValueError):
            parse_equation(malicious, variables)


def test_solver_reports_multiple_roots_no_solution_and_forbidden_target():
    x = VariableDefinition("x", "x", "meter", "output", True)
    y = VariableDefinition("y", "y", "meter**2", "input", True)
    quadratic = _definition("x**2 - y", (x, y))
    result = solve_for_variable(quadratic, "x")
    assert result.status == "multiple_solutions"
    assert len(result.solutions) == 2

    impossible = _definition("1", (x,))
    assert solve_for_variable(impossible, "x").status == "no_solution"

    fixed = VariableDefinition("k", "constant", "dimensionless", "constant", False)
    with pytest.raises(ValueError, match="cannot be an unknown"):
        solve_for_variable(_definition("k - 1", (fixed,)), "k")


def test_unit_parsing_conversion_compatibility_and_equation_dimensions():
    two_solar_radii = parse_quantity("2", "solar_radius")
    meters = convert_quantity(two_solar_radii, "meter")
    assert str(meters.magnitude) == "1391400000.0"
    assert check_compatible_units(two_solar_radii, parse_quantity("1", "meter"))
    assert not check_compatible_units(
        parse_quantity("1", "meter"),
        parse_quantity("1", "second"),
    )

    equation = _definition(
        "L - 4*pi*R**2*sigma*T**4",
        (
            VariableDefinition("L", "luminosity", "watt", "output", True),
            VariableDefinition("R", "radius", "meter", "input", True),
            VariableDefinition(
                "sigma",
                "Stefan-Boltzmann constant",
                "watt / meter**2 / kelvin**4",
                "constant",
                False,
            ),
            VariableDefinition("T", "temperature", "kelvin", "input", True),
        ),
    )
    dimensions = validate_equation_dimensions(equation)
    assert dimensions.dimensionality == parse_quantity("1", "watt").dimensionality

    incompatible = _definition(
        "x + t",
        (
            VariableDefinition("x", "distance", "meter", "input", True),
            VariableDefinition("t", "time", "second", "input", True),
        ),
    )
    with pytest.raises(ValueError, match="incompatible dimensions"):
        validate_equation_dimensions(incompatible)

    with pytest.raises(ValueError, match="incompatible unit"):
        convert_quantity(parse_quantity("1", "meter"), "second")


def test_calculator_uses_sourced_seed_constant_units_and_precision(connection):
    equation_id = connection.execute(
        "SELECT equation_id FROM equations WHERE name = ?",
        ("Stefan-Boltzmann luminosity",),
    ).fetchone()[0]
    equation = load_equation_definition(connection, equation_id)
    result = calculate(
        equation,
        {
            "R": {"value": "2", "unit": "solar_radius"},
            "T": {"value": "6000", "unit": "kelvin"},
        },
        "L",
    )
    assert result.status == "success"
    assert result.final_numerical_result == "2E+27"
    assert result.final_unit == "watt"
    assert result.converted_values["R"] == "1391400000.0"
    assert result.original_units["R"] == "solar_radius"
    assert result.source_citations
    assert result.significant_figure_information is not None
    assert result.significant_figure_information.reported_significant_figures == 1
    assert result.assumptions is not None


def test_calculator_reports_missing_values_and_rejects_bad_units(connection):
    equation_id = connection.execute(
        "SELECT equation_id FROM equations WHERE name = ?",
        ("Stefan-Boltzmann luminosity",),
    ).fetchone()[0]
    equation = load_equation_definition(connection, equation_id)
    missing = calculate(equation, {"R": ("2", "meter")}, "L")
    assert missing.status == "missing_information"
    assert missing.missing_variables == ("T",)

    with pytest.raises(ValueError, match="incompatible unit"):
        calculate(
            equation,
            {"R": ("2", "second"), "T": ("6000", "kelvin")},
            "L",
        )
    with pytest.raises(TypeError, match="decimal strings"):
        calculate(
            equation,
            {"R": (2.0, "meter"), "T": ("6000", "kelvin")},
            "L",
        )


def test_calculator_solves_parallax_distance_modulus_and_wien_law(connection):
    examples = (
        (
            "Parsec distance from annual parallax",
            {"p": ("0.1", "arcsecond")},
            "d",
            "1E+1",
            "parsec",
        ),
        (
            "Distance modulus",
            {
                "m": ("8", "dimensionless"),
                "M": ("3", "dimensionless"),
            },
            "d",
            "1E+2",
            "parsec",
        ),
        (
            "Wien wavelength displacement law",
            {"T": ("6000", "kelvin")},
            "lambda_peak",
            "5E-7",
            "meter",
        ),
    )
    for name, known, target, expected_value, expected_unit in examples:
        equation_id = connection.execute(
            "SELECT equation_id FROM equations WHERE name = ?",
            (name,),
        ).fetchone()[0]
        result = calculate(
            load_equation_definition(connection, equation_id),
            known,
            target,
        )
        assert result.status == "success"
        assert result.final_numerical_result == expected_value
        assert result.final_unit == expected_unit
        assert result.source_citations


def test_added_source_backed_equations_have_valid_dimensions_and_solve(connection):
    examples = (
        (
            "Newtonian gravitational force",
            {"m1": ("1", "kilogram"), "m2": ("1", "kilogram"), "r": ("1", "meter")},
            "F",
            "newton",
        ),
        (
            "Hubble recession-velocity relation",
            {
                "H0": ("70", "kilometer / second / megaparsec"),
                "d": ("10", "megaparsec"),
            },
            "v",
            "kilometer / second",
        ),
        (
            "Schwarzschild radius",
            {"M": ("1", "kilogram")},
            "r_s",
            "meter",
        ),
        (
            "Rayleigh diffraction-limited angular resolution",
            {"lam": ("5e-7", "meter"), "D": ("1", "meter")},
            "theta",
            "radian",
        ),
        (
            "Approximate exoplanet transit depth",
            {"Rp": ("1", "meter"), "Rstar": ("100", "meter")},
            "delta",
            "dimensionless",
        ),
        (
            "Binary chirp mass",
            {"m1": ("1", "kilogram"), "m2": ("1", "kilogram")},
            "Mc",
            "kilogram",
        ),
    )
    for name, known_values, target, expected_unit in examples:
        equation_id = connection.execute(
            "SELECT equation_id FROM equations WHERE name = ?",
            (name,),
        ).fetchone()[0]
        equation = load_equation_definition(connection, equation_id)
        validate_equation_dimensions(equation)
        result = calculate(equation, known_values, target)
        assert result.status == "success", name
        assert result.final_unit == expected_unit
        assert result.source_citations, name


def test_curated_guide_equations_are_sourced_dimensionally_valid_and_solvable(
    connection,
):
    examples = (
        (
            "Inverse-square luminosity and flux",
            {"L": ("100", "watt"), "d": ("2", "meter")},
            "F",
            "watt / meter**2",
        ),
        (
            "Nonrelativistic radial Doppler velocity",
            {
                "delta_lambda": ("1e-9", "meter"),
                "lambda0": ("5e-7", "meter"),
            },
            "v",
            "meter / second",
        ),
        (
            "Circular orbit speed from period",
            {"a": ("1e7", "meter"), "P": ("1e3", "second")},
            "v_orbit",
            "meter / second",
        ),
        (
            "Vis-viva orbital speed",
            {
                "M": ("1e24", "kilogram"),
                "r": ("2e7", "meter"),
                "a": ("3e7", "meter"),
            },
            "v",
            "meter / second",
        ),
        (
            "Uniform-sphere free-fall time",
            {"rho": ("1e-18", "kilogram / meter**3")},
            "t_ff",
            "second",
        ),
        (
            "Enclosed mass from circular rotation",
            {"v_rot": ("2e5", "meter / second"), "r": ("1e20", "meter")},
            "M",
            "kilogram",
        ),
        (
            "Pulsar characteristic age",
            {
                "P": ("0.033", "second"),
                "Pdot": ("4.2e-13", "second / second"),
            },
            "tau_c",
            "second",
        ),
        (
            "Scalar virial equilibrium",
            {"U": ("-2", "joule")},
            "K",
            "joule",
        ),
    )
    for name, known_values, target, expected_unit in examples:
        equation_id = connection.execute(
            "SELECT equation_id FROM equations WHERE name = ?",
            (name,),
        ).fetchone()[0]
        equation = load_equation_definition(connection, equation_id)
        validate_equation_dimensions(equation)
        result = calculate(
            equation,
            known_values,
            target,
            allow_unverified=True,
        )
        assert result.status == "success", name
        assert result.final_unit == expected_unit
        assert result.source_citations, name
        assert result.assumptions, name
        assert result.verification_status == "unverified"
        assert any("unverified" in warning for warning in result.warnings)


def test_unverified_equations_require_an_explicit_experimental_opt_in(connection):
    equation_id = connection.execute(
        "SELECT equation_id FROM equations WHERE name = ?",
        ("Inverse-square luminosity and flux",),
    ).fetchone()[0]
    equation = load_equation_definition(connection, equation_id)
    values = {"L": ("100", "watt"), "d": ("2", "meter")}

    with pytest.raises(ValueError, match="is unverified"):
        calculate(equation, values, "F")

    result = calculate(
        equation,
        values,
        "F",
        allow_unverified=True,
    )
    assert result.status == "success"
    assert result.verification_status == "unverified"
    assert any("experimental use" in warning for warning in result.warnings)


def test_kepler_calculation_warns_and_cites_approximate_solar_mass(connection):
    equation_id = connection.execute(
        "SELECT equation_id FROM equations WHERE name = ?",
        ("Newtonian two-body Kepler third law",),
    ).fetchone()[0]
    equation = load_equation_definition(connection, equation_id)
    result = calculate(
        equation,
        {
            "a": ("1", "astronomical_unit"),
            "M": ("1", "solar_mass"),
        },
        "P",
    )
    assert result.status == "ambiguous_solution"
    assert len(result.possible_solutions) == 2
    assert any("uncertainty is not propagated" in item for item in result.warnings)
    assert any("IAU 2015 Resolution B3" in item for item in result.source_citations)
    assert any("NIST, CODATA" in item for item in result.source_citations)


def test_significant_figure_policy_is_conservative_and_documented():
    assert count_significant_figures("1.2300") == 5
    assert count_significant_figures("6000") == 1
    assert round_to_significant_figures(Decimal("12.345"), 3) == Decimal("12.3")
    with pytest.raises(ValueError, match="positive"):
        round_to_significant_figures(Decimal("1"), 0)
