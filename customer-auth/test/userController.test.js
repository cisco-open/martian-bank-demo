/**
 * Copyright (c) 2026 Cisco Systems, Inc. and its affiliates All rights reserved.
 * Use of this source code is governed by a BSD-style
 * license that can be found in the LICENSE file.
 */
import {
  beforeEach, afterAll, describe, expect, jest, test,
} from '@jest/globals';

const User = { findOne: jest.fn(), create: jest.fn() };
jest.unstable_mockModule('../models/userModel.js', () => ({ default: User }));
const {
  registerUser, authUser, logoutUser, getUserProfile, updateUserProfile,
} = await import('../controllers/userController.js');

const originalNodeEnv = process.env.NODE_ENV;
const publicUser = { _id: 'user-1', name: 'Ada', email: 'ada@example.test' };
const registration = { name: 'Ada', email: publicUser.email, password: 'test-password' };

beforeEach(() => {
  jest.resetAllMocks();
  process.env.NODE_ENV = 'production';
});

afterAll(() => {
  if (originalNodeEnv === undefined) delete process.env.NODE_ENV;
  else process.env.NODE_ENV = originalNodeEnv;
});

async function invoke(controller, body = {}) {
  const res = { statusCode: 200 };
  res.status = jest.fn((code) => {
    res.statusCode = code;
    return res;
  });
  res.json = jest.fn(() => res);
  const next = jest.fn();
  await controller({ body }, res, next);
  expect(next).not.toHaveBeenCalled();
  expect(res.json).toHaveBeenCalledTimes(1);
  return res;
}

function expectError(res, status, message) {
  expect(res.statusCode).toBe(status);
  expect(res.json).toHaveBeenCalledWith(expect.objectContaining({ message, stack: null }));
}

describe('registration', () => {
  test('creates the user and returns only public fields', async () => {
    User.findOne.mockResolvedValue(null);
    User.create.mockResolvedValue({ ...publicUser, password: 'stored-hash' });

    const res = await invoke(registerUser, registration);

    expect(User.findOne).toHaveBeenCalledWith({ email: publicUser.email });
    expect(User.create).toHaveBeenCalledWith(registration);
    expect(res.statusCode).toBe(200);
    expect(res.json).toHaveBeenCalledWith(publicUser);
  });

  test.each(['name', 'email', 'password'])('rejects missing %s before database access', async (field) => {
    const body = { ...registration };
    delete body[field];
    const res = await invoke(registerUser, body);
    expectError(res, 400, 'Name, email and password are required');
    expect(User.findOne).not.toHaveBeenCalled();
    expect(User.create).not.toHaveBeenCalled();
  });

  test('does not create a duplicate user', async () => {
    User.findOne.mockResolvedValue(publicUser);
    const res = await invoke(registerUser, registration);
    expectError(res, 400, 'User already exists');
    expect(User.create).not.toHaveBeenCalled();
  });

  test('reports an unsuccessful create', async () => {
    User.findOne.mockResolvedValue(null);
    User.create.mockResolvedValue(null);
    expectError(await invoke(registerUser, registration), 400, 'Invalid user data');
  });

  test.each(['findOne', 'create'])('handles a %s failure', async (method) => {
    User.findOne.mockResolvedValue(null);
    User[method].mockRejectedValue(new Error('Database unavailable'));
    expectError(await invoke(registerUser, registration), 500, 'Database unavailable');
  });
});

describe('login', () => {
  test('checks the supplied password and returns public fields', async () => {
    const user = { ...publicUser, password: 'stored-hash', matchPassword: jest.fn().mockResolvedValue(true) };
    User.findOne.mockResolvedValue(user);

    const res = await invoke(authUser, registration);

    expect(User.findOne).toHaveBeenCalledWith({ email: publicUser.email });
    expect(user.matchPassword).toHaveBeenCalledWith(registration.password);
    expect(res.statusCode).toBe(200);
    expect(res.json).toHaveBeenCalledWith(publicUser);
  });

  test.each(['email', 'password'])('rejects missing %s before database access', async (field) => {
    const body = { ...registration };
    delete body[field];
    expectError(await invoke(authUser, body), 400, 'Email and password are required');
    expect(User.findOne).not.toHaveBeenCalled();
  });

  test.each([null, false])('rejects absent users and nonmatching passwords (%s)', async (match) => {
    User.findOne.mockResolvedValue(match === null ? null : {
      ...publicUser, matchPassword: jest.fn().mockResolvedValue(match),
    });
    const res = await invoke(authUser, registration);
    expectError(res, 400, 'Invalid email or password');
    expect(res.json.mock.calls[0][0].status).toBe(false);
  });

  test('handles a lookup failure', async () => {
    User.findOne.mockRejectedValue(new Error('Database unavailable'));
    expectError(await invoke(authUser, registration), 500, 'Database unavailable');
  });

  test('handles a password comparison failure', async () => {
    User.findOne.mockResolvedValue({
      ...publicUser, matchPassword: jest.fn().mockRejectedValue(new Error('Comparison failed')),
    });
    expectError(await invoke(authUser, registration), 500, 'Comparison failed');
  });
});

describe('profile', () => {
  test('reads a profile without returning the stored password', async () => {
    User.findOne.mockResolvedValue({ ...publicUser, password: 'stored-hash' });
    const res = await invoke(getUserProfile, { email: publicUser.email });
    expect(User.findOne).toHaveBeenCalledWith({ email: publicUser.email });
    expect(res.statusCode).toBe(200);
    expect(res.json).toHaveBeenCalledWith(publicUser);
  });

  test.each([['read', getUserProfile], ['update', updateUserProfile]])('%s returns 404 when absent', async (_, controller) => {
    User.findOne.mockResolvedValue(null);
    expectError(await invoke(controller, { email: publicUser.email }), 404, 'User not found');
  });

  test.each([['read', getUserProfile], ['update', updateUserProfile]])('%s handles a lookup failure', async (_, controller) => {
    User.findOne.mockRejectedValue(new Error('Database unavailable'));
    expectError(await invoke(controller, { email: publicUser.email }), 500, 'Database unavailable');
  });

  test.each([undefined, 'replacement-password'])('saves a profile with password %s', async (password) => {
    const saved = { ...publicUser, password: 'saved-hash' };
    const user = { ...publicUser, password: 'stored-hash', save: jest.fn().mockResolvedValue(saved) };
    User.findOne.mockResolvedValue(user);
    const body = { email: publicUser.email };
    if (password !== undefined) body.password = password;

    const res = await invoke(updateUserProfile, body);

    expect(User.findOne).toHaveBeenCalledWith({ email: publicUser.email });
    expect(user.password).toBe(password === undefined ? 'stored-hash' : password);
    expect(user.save).toHaveBeenCalledTimes(1);
    expect(res.statusCode).toBe(200);
    expect(res.json).toHaveBeenCalledWith(publicUser);
  });

  test('handles a save failure', async () => {
    User.findOne.mockResolvedValue({
      ...publicUser, save: jest.fn().mockRejectedValue(new Error('Save failed')),
    });
    expectError(await invoke(updateUserProfile, registration), 500, 'Save failed');
  });
});

test('logout returns the acknowledgement without a database call', async () => {
  const res = await invoke(logoutUser);
  expect(res.statusCode).toBe(200);
  expect(res.json).toHaveBeenCalledWith({ message: 'Logged out successfully' });
  expect(User.findOne).not.toHaveBeenCalled();
  expect(User.create).not.toHaveBeenCalled();
});
