import { jest } from "@jest/globals";
import express from "express";
import http from "http";
import { once } from "events";
import ATM from "../models/atmModel.js";
import { addATM, getATMs, getSpecificATM } from "./atmController.js";
import { errorHandler } from "../middleware/errorMiddleware.js";

function makeResponse() {
  return { status: jest.fn().mockReturnThis(), json: jest.fn() };
}

afterEach(() => jest.restoreAllMocks());

describe("getATMs", () => {
  test.each([
    [{}, { interPlanetary: false }],
    [{ isOpenNow: true }, { interPlanetary: false, isOpen: true }],
    [{ isInterPlanetary: true }, { interPlanetary: true }],
    [{ isOpenNow: true, isInterPlanetary: true }, { interPlanetary: true, isOpen: true }],
  ])("applies the requested filters %j and limits the list to four ATMs", async (body, query) => {
    const matches = ["A", "B", "C", "D", "E"].map(name => ({ name }));
    const find = jest.spyOn(ATM, "find").mockResolvedValue(matches);
    const res = makeResponse();

    await getATMs({ body }, res, jest.fn());

    expect(find).toHaveBeenCalledWith(query, { name: 1, coordinates: 1, address: 1, isOpen: 1 });
    expect(res.status).toHaveBeenCalledWith(200);
    const [result] = res.json.mock.calls[0];
    expect(result).toHaveLength(4);
    expect(new Set(result).size).toBe(4);
    expect(matches).toEqual(expect.arrayContaining(result));
  });

  test("returns an empty list when no ATMs match", async () => {
    jest.spyOn(ATM, "find").mockResolvedValue([]);
    const res = makeResponse();
    await getATMs({ body: {} }, res, jest.fn());
    expect(res.status).toHaveBeenCalledWith(200);
    expect(res.json).toHaveBeenCalledWith([]);
  });
});

describe("getSpecificATM", () => {
  test("looks up the requested ID and returns the ATM details", async () => {
    const details = {
      coordinates: { latitude: 12, longitude: 34 },
      timings: { monFri: "09:00-17:00" },
      atmHours: "business hours",
      numberOfATMs: 2,
      isOpen: true,
    };
    const find = jest.spyOn(ATM, "findById").mockResolvedValue({ name: "Central", ...details });
    const res = makeResponse();

    await getSpecificATM({ params: { id: "abc" } }, res, jest.fn());

    expect(find).toHaveBeenCalledWith("abc");
    expect(res.status).toHaveBeenCalledWith(200);
    expect(res.json).toHaveBeenCalledWith(details);
  });

  test("returns 404 for a missing ATM", async () => {
    jest.spyOn(ATM, "findById").mockResolvedValue(null);
    const res = makeResponse();
    await getSpecificATM({ params: { id: "missing" } }, res, jest.fn());
    expect(res.status).toHaveBeenCalledWith(404);
    expect(res.json).toHaveBeenCalledWith({ message: "ATM information not found" });
  });

  test("forwards a failed lookup to Express without sending a response", async () => {
    const error = new Error("database unavailable");
    jest.spyOn(ATM, "findById").mockRejectedValue(error);
    const res = makeResponse();
    const next = jest.fn();

    await getSpecificATM({ params: { id: "abc" } }, res, next);

    expect(next).toHaveBeenCalledWith(error);
    expect(res.json).not.toHaveBeenCalled();
  });

  test("a missing ATM sends one HTTP response without entering error middleware", async () => {
    jest.spyOn(ATM, "findById").mockResolvedValue(null);
    const errors = [];
    const app = express();
    app.get("/atm/:id", getSpecificATM);
    app.use((err, req, res, next) => {
      errors.push(err);
      errorHandler(err, req, res, next);
    });
    app.use((err, req, res, next) => {
      errors.push(err);
      if (!res.writableEnded) res.end();
    });
    const server = app.listen(0, "127.0.0.1");
    try {
      await once(server, "listening");
      const response = await new Promise((resolve, reject) => {
        http.get(`http://127.0.0.1:${server.address().port}/atm/missing`, res => {
          let body = "";
          res.setEncoding("utf8");
          res.on("data", chunk => { body += chunk; });
          res.on("end", () => resolve({ status: res.statusCode, body: JSON.parse(body) }));
          res.on("error", reject);
        }).on("error", reject);
      });
      expect(response).toEqual({ status: 404, body: { message: "ATM information not found" } });
      expect(errors).toEqual([]);
    } finally {
      await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
    }
  });
});

describe("addATM", () => {
  const details = {
    name: "Central",
    address: { street: "1 Main St", city: "Pune", state: "MH", zip: "411001" },
    coordinates: { latitude: 18.52, longitude: 73.85 },
    timings: { monFri: "09:00-17:00", satSun: "closed", holidays: "closed" },
    atmHours: "business hours",
    numberOfATMs: 2,
    isOpen: true,
    interPlanetary: false,
  };
  const { address, coordinates, timings, ...fields } = details;
  const req = { body: { ...fields, ...address, ...coordinates, ...timings } };

  test("saves the nested model and returns the created ATM", async () => {
    const saved = { ...details, _id: "saved-id" };
    const save = jest.spyOn(ATM.prototype, "save").mockResolvedValue(saved);
    const res = makeResponse();

    await addATM(req, res, jest.fn());

    expect(save).toHaveBeenCalledTimes(1);
    expect(save.mock.instances[0].toObject()).toMatchObject(details);
    expect(res.status).toHaveBeenCalledWith(201);
    expect(res.json).toHaveBeenCalledWith(saved);
  });

  test("passes a database error to Express without reporting success", async () => {
    const error = new Error("database unavailable");
    jest.spyOn(ATM.prototype, "save").mockRejectedValue(error);
    const res = makeResponse();
    const next = jest.fn();

    await addATM(req, res, next);

    expect(next).toHaveBeenCalledWith(error);
    expect(res.json).not.toHaveBeenCalled();
  });
});
