import { useState } from "react";
import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Stack,
} from "@mui/material";
import { InstallMobileRounded } from "@mui/icons-material";

import { openInstallPrompt, useInstalled } from "../install";

export default function InstallAppButton() {
  const installed = useInstalled();
  const [helpOpen, setHelpOpen] = useState(false);

  if (installed) {
    return null;
  }

  const install = () => {
    if (!openInstallPrompt()) {
      setHelpOpen(true);
    }
  };
  const closeHelp = () => setHelpOpen(false);

  return (
    <>
      <ListItemButton onClick={install} sx={{ borderRadius: 3 }}>
        <ListItemIcon sx={{ minWidth: 42 }}>
          <InstallMobileRounded />
        </ListItemIcon>
        <ListItemText primary="Install app" />
      </ListItemButton>
      <Dialog open={helpOpen} onClose={closeHelp}>
        <DialogTitle>Install Spendloom</DialogTitle>
        <DialogContent>
          <Stack spacing={1.5}>
            <DialogContentText>
              Your browser didn&apos;t offer its install window. You can install it from the browser&apos;s menu:
            </DialogContentText>
            <DialogContentText>
              <b>Android, Chrome:</b> ⋮ → Add to home screen → Install.
            </DialogContentText>
            <DialogContentText>
              <b>iPhone, Safari:</b> Share → Add to Home Screen.
            </DialogContentText>
            <DialogContentText>
              <b>Computer, Chrome or Edge:</b> the install icon in the address bar.
            </DialogContentText>
            <DialogContentText>
              It may already be installed, so check your apps first.
            </DialogContentText>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={closeHelp}>Close</Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
