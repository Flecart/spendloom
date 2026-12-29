import { ReactNode, useEffect, useState } from "react";
import { Box, Button, Card, CardContent, Collapse, Typography, useMediaQuery } from "@mui/material";
import { ExpandLessRounded, ExpandMoreRounded } from "@mui/icons-material";

interface AddFormCardProps {
  title: string;
  /** Changes whenever the form is asked for from elsewhere, such as the Add menu. 0 means not asked for. */
  openRequest?: number;
  /** A wide screen shows the title only where the page needs it to tell its cards apart. */
  titleOnDesktop?: boolean;
  children: ReactNode;
}

/** A form that is always visible on a wide screen, but folded on a phone so that existing entries come first. */
export default function AddFormCard({ title, openRequest = 0, titleOnDesktop = false, children }: AddFormCardProps) {
  const mobile = useMediaQuery("(max-width:900px)");
  const [open, setOpen] = useState(openRequest > 0);

  useEffect(() => {
    if (openRequest > 0) {
      setOpen(true);
    }
  }, [openRequest]);

  if (!mobile) {
    return (
      <Card>
        <CardContent>
          {titleOnDesktop && (
            <Typography variant="h6" fontWeight={750} sx={{ mb: 2 }}>{title}</Typography>
          )}
          {children}
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <Button
        fullWidth
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        endIcon={open ? <ExpandLessRounded /> : <ExpandMoreRounded />}
        sx={{ justifyContent: "space-between", px: 2, py: 1.5, fontSize: "1rem" }}
      >
        {title}
      </Button>
      <Collapse in={open}>
        <Box sx={{ px: 2, pt: 1, pb: 2 }}>{children}</Box>
      </Collapse>
    </Card>
  );
}
