import config


def average(rows, key):
    values = [row[key] for row in rows if row[key] is not None]
    return sum(values) / len(values) if values else None


def analyse(rows, connected):
    result = {"status": "offline", "summary": "The Arduino is not connected.", "notes": [], "causes": []}
    if not connected:
        return result

    voltage = average(rows, "voltage")
    if voltage is None:
        result["summary"] = "No readings in the last minute."
        return result

    temperature = average(rows, "temperature")
    dew_point = average(rows, "dew_point")
    thermal_loss = average(rows, "thermal_loss")
    ratio = voltage / config.rated_voltage * 100
    notes = result["notes"]

    notes.append(f"Voltage is {voltage:.2f} V, {ratio:.0f}% of the rated {config.rated_voltage:.1f} V.")
    if thermal_loss:
        notes.append(f"Heat is costing about {thermal_loss:.1f}% of the output.")
    if temperature is not None and temperature >= config.temperature_threshold:
        notes.append(f"Air temperature is {temperature:.1f} °C, above the {config.temperature_threshold} °C limit.")
    if temperature is not None and dew_point is not None and temperature - dew_point < 3:
        notes.append(f"Dew point is {dew_point:.1f} °C, so moisture may form on the panel.")

    if voltage < config.dark_voltage:
        result.update(status="dark", summary="It is dark or the panel is disconnected.")
        return result

    shortfall = 100 - ratio
    if shortfall <= config.loss_threshold:
        result.update(status="ok", summary="Voltage is in the expected range.")
        return result

    result["status"] = "check" if shortfall <= 2 * config.loss_threshold else "low"
    result["summary"] = (
        f"Voltage is {shortfall:.0f}% below rated. Check for shade, then clean the panel "
        "and record an experiment before and after to compare."
    )
    result["causes"] = ["Shade or clouds", "Dust or dirt on the panel", "A loose wire"]
    if thermal_loss and thermal_loss > 5:
        result["causes"].append("The panel is too hot")
    return result
