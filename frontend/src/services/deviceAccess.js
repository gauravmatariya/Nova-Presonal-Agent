import { createContext } from 'react';

// The signed-in account is the renderer's source of truth. Electron also
// enforces these grants when a renderer requests access to local hardware.
export const DeviceAccess = createContext(null);
