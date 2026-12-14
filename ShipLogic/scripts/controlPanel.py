from flask import Flask, render_template, jsonify, request
from ShipDisplay import start_display
start_display()

from ShipLogic import (
    game, LANDING_SPEED, START_FUEL, GRAVITY,
    MIN_GRAVITY, MAX_GRAVITY, MIN_FUEL, MAX_FUEL,
)

app = Flask(__name__)


@app.route("/")
def bienvenue():
    return render_template(
        "panel.html",
        landing_speed=LANDING_SPEED,
        start_fuel=START_FUEL,
        gravity=GRAVITY,
        min_gravity=MIN_GRAVITY, max_gravity=MAX_GRAVITY,
        min_fuel=MIN_FUEL, max_fuel=MAX_FUEL,
    )


@app.route("/api/state")
def state():
    return jsonify(game.snapshot())


@app.route("/api/start", methods=["POST"])
def start():
    options = request.get_json(silent=True) or {}
    game.start(gravity=options.get("gravity"), fuel=options.get("fuel"))
    return jsonify(game.snapshot())


@app.route("/api/quit", methods=["POST"])
def quit_game():
    game.quit()
    return jsonify(game.snapshot())